"""MusicBrainz WS/2 client (M10 metadata enrichment).

User-triggered only (no polling): search Works (classical) and Recordings
(modern), then look up one entity for its full details. MusicBrainz API rules
are respected here: a contactable User-Agent, at most one request per second
on average per IP (enforced by a process-wide throttle), and 503 responses
surfaced as a readable error instead of being retried blindly.
"""

import contextlib
import logging
import threading
from time import monotonic, sleep
from typing import Literal

import httpx2

from lemoncello import __version__
from lemoncello.config import settings

logger = logging.getLogger("lemoncello.musicbrainz")

EntityType = Literal["work", "recording"]

# MusicBrainz asks for max. 1 request/second on average per IP: keep a margin.
_MIN_INTERVAL_SECONDS = 1.1
_HTTP_TIMEOUT_SECONDS = 10
_SEARCH_LIMIT = 10
# Cap on a single retry backoff, so a busy MusicBrainz cannot stall a request
# for minutes (worst case with the default 5 attempts: ~13 s of backoff).
_MAX_RETRY_DELAY_SECONDS = 5.0

_throttle_lock = threading.Lock()
_last_request_at = 0.0

# In-memory cache of WS/2 responses: MusicBrainz rate-limits per IP and the
# enrichment flow re-fetches the same entity (preview, then apply) — repeat
# consultations are served locally instead of re-requesting. Per-process,
# TTL-bound (MUSICBRAINZ_CACHE_TTL_SECONDS, 0 disables); traffic is
# user-triggered only, so unbounded size is acceptable.
_cache: dict[tuple, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


class MusicBrainzError(Exception):
    """Readable failure of a MusicBrainz call, mapped to an HTTP status by the API."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _user_agent() -> str:
    """Contactable User-Agent (MusicBrainz requirement): app version + contact URL."""
    return settings.musicbrainz_user_agent or (
        f"Lemoncello/{__version__} ( https://github.com/Bylos/lemoncello )"
    )


def _throttle() -> None:
    """Enforce the MusicBrainz rate limit: one request per _MIN_INTERVAL_SECONDS max."""
    global _last_request_at
    with _throttle_lock:
        wait = _MIN_INTERVAL_SECONDS - (monotonic() - _last_request_at)
        if wait > 0:
            sleep(wait)
        _last_request_at = monotonic()


def _retry_delay_seconds(resp: httpx2.Response, attempt: int) -> float:
    """Wait before retrying a 503: honor MusicBrainz's Retry-After header,
    with a capped exponential backoff on top of the throttle interval."""
    retry_after = 1.0
    with contextlib.suppress(TypeError, ValueError):
        retry_after = max(1.0, float(resp.headers.get("retry-after", 1)))
    backoff = _MIN_INTERVAL_SECONDS * (2 ** (attempt - 1))
    return min(max(retry_after, backoff), _MAX_RETRY_DELAY_SECONDS)


def _busy_detail(resp: httpx2.Response) -> str:
    """MusicBrainz's own error message from a 503 body, when readable."""
    try:
        body = resp.json()
        if isinstance(body, dict) and isinstance(body.get("error"), str):
            return body["error"]
    except ValueError:
        pass
    return "web server busy"


def _http_get_json(path: str, params: dict) -> dict:
    """GET ``{musicbrainz_base_url}/{path}`` with ``fmt=json``.

    Repeat calls with the same path+params are served from the in-memory cache
    (no HTTP request, no throttle wait). A 503 — MusicBrainz load-shedding its
    busy search service — is retried up to ``MUSICBRAINZ_MAX_ATTEMPTS`` total
    attempts with a capped exponential backoff honoring ``Retry-After``; every
    attempt still goes through the process-wide throttle, so the aggregate rate
    stays within the 1 req/s rule. Other errors are not retried. Transport and
    HTTP failures are mapped to MusicBrainzError with the status code the API
    should return (502 unreachable, 503 busy, 422 bad query).
    """
    key = (path, tuple(sorted(params.items())))
    ttl = settings.musicbrainz_cache_ttl_seconds
    if ttl > 0:
        with _cache_lock:
            hit = _cache.get(key)
            if hit is not None and monotonic() - hit[0] < ttl:
                return hit[1]
    url = f"{settings.musicbrainz_base_url.rstrip('/')}/{path}"
    attempts = max(1, settings.musicbrainz_max_attempts)
    for attempt in range(1, attempts + 1):
        _throttle()
        try:
            resp = httpx2.get(
                url,
                params={**params, "fmt": "json"},
                headers={"User-Agent": _user_agent(), "Accept": "application/json"},
                timeout=_HTTP_TIMEOUT_SECONDS,
            )
        except httpx2.HTTPError as e:
            raise MusicBrainzError(f"Cannot reach MusicBrainz: {e}") from None
        if resp.status_code == 503 and attempt < attempts:
            delay = _retry_delay_seconds(resp, attempt)
            logger.warning(
                "MusicBrainz busy (503) on %s — attempt %d/%d, retrying in %.1fs",
                path,
                attempt,
                attempts,
                delay,
            )
            sleep(delay)
            continue
        if resp.status_code == 503:
            message = f"MusicBrainz is busy ({_busy_detail(resp)})"
            if attempts > 1:
                message += f" — retried {attempts} times"
            raise MusicBrainzError(message + ", please retry later", status_code=503)
        if resp.status_code == 400:
            raise MusicBrainzError(
                "MusicBrainz rejected the search query — check the syntax", status_code=422
            )
        if resp.status_code >= 400:
            raise MusicBrainzError(f"MusicBrainz returned HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError:
            raise MusicBrainzError("MusicBrainz returned an unreadable response") from None
        if ttl > 0:
            with _cache_lock:
                _cache[key] = (monotonic(), data)
        return data
    # Unreachable: every loop iteration returns, raises or continues, and the
    # last iteration cannot continue.
    raise MusicBrainzError("MusicBrainz is busy", status_code=503)


def _artist_credit(entity: dict) -> str | None:
    """The credited artist string of a Recording ('artist-credit' + joinphrases)."""
    parts = []
    for credit in entity.get("artist-credit") or []:
        name = credit.get("name") or (credit.get("artist") or {}).get("name") or ""
        parts.append(f"{name}{credit.get('joinphrase') or ''}")
    return "".join(parts).strip() or None


def _work_composers(work: dict) -> str | None:
    """Composer names from the Work's explicit 'composer' relationships.

    Only the composer relationship counts: performers, dedications and other
    relations must not leak into the composer field.
    """
    names: list[str] = []
    for rel in work.get("relations") or []:
        if rel.get("type") != "composer":
            continue
        name = (rel.get("artist") or {}).get("name") or rel.get("name")
        if name and name not in names:
            names.append(name)
    return ", ".join(names) or None


def search(entity_type: EntityType, query: str) -> list[dict]:
    """Search Works or Recordings, returning candidate dicts
    (mbid, entity_type, title, composer, score).

    Recordings carry their artist credit in the search results; Works expose
    the composer only on the entity lookup (the preview step fetches it).
    """
    data = _http_get_json(entity_type, {"query": query, "limit": _SEARCH_LIMIT})
    key = "works" if entity_type == "work" else "recordings"
    candidates = []
    for item in data.get(key) or []:
        candidates.append(
            {
                "mbid": item.get("id"),
                "entity_type": entity_type,
                "title": item.get("title"),
                "composer": _artist_credit(item) if entity_type == "recording" else None,
                "score": item.get("score"),
            }
        )
    return [c for c in candidates if c["mbid"] and c["title"]]


def fetch_entity(entity_type: EntityType, mbid: str) -> dict:
    """Full details of one entity: title + composer.

    Work: the explicit composer relationship (lookup with inc=artist-rels).
    Recording: the artist credit. The composer field of a Lemoncello score is
    a functional artist/composer field — these two sources must not be confused.
    """
    if entity_type == "work":
        data = _http_get_json(f"work/{mbid}", {"inc": "artist-rels"})
        composer = _work_composers(data)
    else:
        data = _http_get_json(f"recording/{mbid}", {})
        composer = _artist_credit(data)
    return {
        "mbid": mbid,
        "entity_type": entity_type,
        "title": data.get("title"),
        "composer": composer,
    }
