"""MusicBrainz WS/2 client (M10 metadata enrichment).

User-triggered only (no polling): search Works (classical) and Recordings
(modern), then look up one entity for its full details. MusicBrainz API rules
are respected here: a contactable User-Agent, at most one request per second
on average per IP (enforced by a process-wide throttle), and 503 responses
surfaced as a readable error instead of being retried blindly.
"""

import contextlib
import logging
import re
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
# Candidates returned to the user; recordings are fetched in a wider raw window
# so parasite versions (live, remix, compilations) can be ranked down instead
# of filling the whole page. 100 is the maximum page size of the WS/2 search.
_SEARCH_LIMIT = 10
_SEARCH_FETCH_LIMIT = 100
# Cap on paginated fetches (300 matches max) so a huge result set cannot stall
# a search behind the 1 req/s throttle.
_MAX_PAGES = 3
_MAX_GENRES = 3
# Cap on a single retry backoff, so a busy MusicBrainz cannot stall a request
# for minutes (worst case with the default 5 attempts: ~13 s of backoff).
_MAX_RETRY_DELAY_SECONDS = 5.0

# Variant ranking for recording candidates: the original studio album version
# first, then single/EP/other, compilations, live takes, remixes last.
_VARIANT_RANK = {
    "album": 0,
    "single": 1,
    "ep": 1,
    "other": 1,
    "compilation": 2,
    "live": 3,
    "remix": 4,
}
# Whole-word keyword match: "stereo mix" must not read as a remix, "Olive" as live.
_VARIANT_KEYWORDS = (
    ("live", re.compile(r"\blive\b", re.IGNORECASE)),
    ("remix", re.compile(r"\bremix\b", re.IGNORECASE)),
)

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


def _clean_query(query: str) -> str:
    """Strip double quotes so user input cannot break the lucene query syntax."""
    return query.replace('"', " ").strip()


def _release_groups(item: dict) -> list[dict]:
    """The release-groups of a recording's releases. Search results and lookups
    both embed them, with primary-type and secondary-types when present."""
    return [
        rg for rel in item.get("releases") or [] if (rg := rel.get("release-group")) is not None
    ]


def _recording_variant(item: dict) -> str:
    """Tag a recording candidate: 'album' (the original studio version), then
    single/ep/other, compilation, live, remix.

    Whole-word keywords in the title/disambiguation win (a live take can sit on
    a clean-looking release); then a release-group that is a plain Album with
    no secondary types marks the original; then the secondary/primary types.
    """
    text = f"{item.get('title') or ''} {item.get('disambiguation') or ''}"
    for variant, pattern in _VARIANT_KEYWORDS:
        if pattern.search(text):
            return variant
    groups = _release_groups(item)
    if any(
        rg.get("primary-type") == "Album" and not (rg.get("secondary-types") or []) for rg in groups
    ):
        return "album"
    secondaries = {st for rg in groups for st in (rg.get("secondary-types") or [])}
    if "Live" in secondaries:
        return "live"
    if "Remix" in secondaries:
        return "remix"
    if "Compilation" in secondaries:
        return "compilation"
    primary = {rg.get("primary-type") for rg in groups}
    if "Single" in primary:
        return "single"
    if "EP" in primary:
        return "ep"
    return "other"


def _best_release(item: dict) -> dict | None:
    """The release to display for a recording: prefer an Official release whose
    release-group is a plain Album (no secondary types), earliest date first;
    otherwise the first release."""
    releases = item.get("releases") or []
    if not releases:
        return None

    def rank(rel: dict) -> tuple:
        rg = rel.get("release-group") or {}
        clean_album = rg.get("primary-type") == "Album" and not (rg.get("secondary-types") or [])
        return (
            0 if clean_album else 1,
            0 if rel.get("status") == "Official" else 1,
            rel.get("date") or "9999",
        )

    return sorted(releases, key=rank)[0]


def _recording_candidate(item: dict) -> dict:
    best = _best_release(item) or {}
    rg = best.get("release-group") or {}
    credits = item.get("artist-credit") or []
    first_artist = (credits[0].get("artist") or {}) if credits else {}
    return {
        "mbid": item.get("id"),
        "entity_type": "recording",
        "title": item.get("title"),
        "composer": _artist_credit(item),
        "artist_mbid": first_artist.get("id"),
        "disambiguation": item.get("disambiguation"),
        "variant": _recording_variant(item),
        "album": best.get("title") or rg.get("title"),
        "album_date": best.get("date") or item.get("first-release-date"),
        "release_group_mbid": rg.get("id"),
        "score": item.get("score"),
    }


def _split_title_artist(query: str) -> tuple[str, list[str]]:
    """Split a user input on commas: « title, artist » -> (title, [artist hints]).

    The recording title is matched as an exact phrase, so an artist name typed
    after a comma must not stay in the title phrase (no recording is titled
    « All the small things, blink 182 »)."""
    parts = [p for p in (segment.strip() for segment in query.split(",")) if p]
    if not parts:
        return _clean_query(query), []
    return _clean_query(parts[0]), [_clean_query(p) for p in parts[1:]]


def resolve_artist(name: str) -> tuple[str, str] | None:
    """Resolve an artist name to (MBID, canonical name) via MusicBrainz's fuzzy
    artist search. Free text, not a phrase query: a phrase needs the exact
    punctuation (« Blink 182 » with a space matches nothing, while the artist
    is « blink‐182 » with a hyphen); free text resolves it to the right MBID.
    Returns the top-scored artist, or None when nothing matches."""
    data = _http_get_json("artist", {"query": _clean_query(name), "limit": 5})
    artists = [a for a in data.get("artists") or [] if a.get("id") and a.get("name")]
    if not artists:
        return None
    best = max(artists, key=lambda a: a.get("score") or 0)
    return best["id"], best["name"]


def _recording_search_all(mb_query: str) -> list[dict]:
    """Fetch the matches of a recording query, paginated (pages of
    _SEARCH_FETCH_LIMIT, capped at _MAX_PAGES), deduplicated by MBID.

    MusicBrainz scores saturate (many recordings share score 100) and the order
    within a score is arbitrary per search replica: a single window can miss
    the original take entirely (observed on Radiohead « No Surprises » —
    count=271, the OK Computer take outside the first window on one replica,
    which is what put a bootleg first in the UI). Paginating until the count is
    covered makes the result deterministic."""
    candidates: dict[str, dict] = {}
    for page in range(_MAX_PAGES):
        data = _http_get_json(
            "recording",
            {
                "query": mb_query,
                "limit": _SEARCH_FETCH_LIMIT,
                "offset": page * _SEARCH_FETCH_LIMIT,
            },
        )
        recordings = data.get("recordings") or []
        for item in recordings:
            candidate = _recording_candidate(item)
            if candidate["mbid"] and candidate["title"]:
                candidates.setdefault(candidate["mbid"], candidate)
        count = data.get("count") or 0
        if len(recordings) < _SEARCH_FETCH_LIMIT or len(candidates) >= count:
            break
    return list(candidates.values())


# Separators found in artist credit strings: spaces, ASCII hyphen and the
# Unicode dashes MusicBrainz uses (e.g. « blink‐182 » with U+2010).
_ARTIST_SEPARATORS = re.compile(r"[\s\-‐‑‒–—]+")


def _artist_sort_key(name: str | None) -> str:
    """Normalized artist name for sorting/grouping: case-folded, with all
    separator runs unified to a single ASCII hyphen."""
    return _ARTIST_SEPARATORS.sub("-", (name or "").casefold()).strip("-")


def _rank_recordings(candidates: list[dict]) -> list[dict]:
    """Sort by artist, then variant type (Album versions first), then year
    ascending within each type (oldest first — unknown year last), then title,
    then match score; keep the top _SEARCH_LIMIT.

    Artist credit strings of the same artist vary (« Blink 182 », « blink-182 »,
    « blink‐182 » with a U+2010 hyphen): separators are normalized so one
    artist forms a single group — otherwise a fragment sorting earlier as a
    plain string (the space variant) would push its compilations ahead of the
    original album takes. The year is the displayed album date: ordering by it
    surfaces the original (oldest) album take at the top of each type."""
    candidates.sort(
        key=lambda c: (
            _artist_sort_key(c["composer"]),
            _VARIANT_RANK.get(c["variant"], 1),
            c["album_date"] or "9999",
            (c["title"] or "").casefold(),
            -(c["score"] or 0),
        )
    )
    return candidates[:_SEARCH_LIMIT]


# Recording searches only consider recordings with at least one OFFICIAL
# release: bootlegs and promo-only releases are noise for metadata enrichment
# (a bootleg « Unplugged & Unloved » once outranked the OK Computer original
# in the UI) and they inflate the match count far beyond the fetch window
# (Radiohead « No Surprises »: 271 matches, 27 official).
_OFFICIAL = " AND status:Official"


def search(
    entity_type: EntityType, query: str, artist_name: str | None = None
) -> tuple[list[dict], str | None]:
    """Search Works or Recordings; returns (candidates, used_artist).

    Works keep the verbatim query (used_artist is None). Recordings are
    searched with every piece of information already known about the song,
    through a fallback chain — the first non-empty result set wins:

    1. the title (the input up to the first comma: an artist typed after a
       comma must not pollute the exact title phrase) constrained to the known
       artist via ``arid:``. The artist name (the hint typed after the comma,
       then the user's ``composer`` field or the file-extracted composer) is
       first resolved to its MBID through MusicBrainz's fuzzy artist search,
       which tolerates punctuation variants (« Blink 182 » -> « blink‐182 »);
    2. the title alone (no artist constraint);
    3. the full input as free text.

    Every recording query also carries ``status:Official`` (see _OFFICIAL) and
    is paginated until the match count is covered (see _recording_search_all).

    ``used_artist`` is the canonical name of the artist the search was
    constrained to (None when the search fell back to the title alone).
    Candidates are tagged by variant (album/single/live/remix/...) and sorted
    by artist, then variant type (Album first), then year ascending within
    each type (oldest first — the original take surfaces at the top)."""
    if entity_type == "work":
        data = _http_get_json("work", {"query": query, "limit": _SEARCH_LIMIT})
        candidates = [
            {
                "mbid": item.get("id"),
                "entity_type": "work",
                "title": item.get("title"),
                "composer": None,
                "score": item.get("score"),
            }
            for item in data.get("works") or []
        ]
        return [c for c in candidates if c["mbid"] and c["title"]], None

    title, hints = _split_title_artist(query)
    # Explicit hints typed after a comma win over the stored metadata.
    artist_names: list[str] = []
    for name in [*hints, *([artist_name] if artist_name else [])]:
        if name and name.casefold() not in {n.casefold() for n in artist_names}:
            artist_names.append(name)

    for name in artist_names[:2]:
        resolved = resolve_artist(name)
        if not resolved:
            continue
        mbid, canonical = resolved
        candidates = _recording_search_all(f'recording:"{title}" AND arid:{mbid}{_OFFICIAL}')
        if candidates:
            return _rank_recordings(candidates), canonical

    candidates = _recording_search_all(f'recording:"{title}"{_OFFICIAL}')
    if candidates:
        return _rank_recordings(candidates), None

    # Last resort: the full input as free text (no field constraint).
    return _rank_recordings(_recording_search_all(f"{_clean_query(query)}{_OFFICIAL}")), None


def _cover_url(release_group_mbid: str | None) -> str | None:
    """The canonical front cover of a release-group (Cover Art Archive)."""
    if not release_group_mbid:
        return None
    base = settings.coverartarchive_base_url.rstrip("/")
    return f"{base}/release-group/{release_group_mbid}/front-500"


def fetch_recording_details(mbid: str) -> dict:
    """Full details of a Recording for preview/apply: title, artist credit,
    best release (album name + date), the release-group's genres and its
    canonical cover URL.

    Genres live on the release-group, not on the recording; they are community
    tags and often absent (None then)."""
    data = _http_get_json(f"recording/{mbid}", {"inc": "artists+releases+release-groups"})
    best = _best_release(data) or {}
    rg = best.get("release-group") or {}
    rg_mbid = rg.get("id")
    genre = None
    if rg_mbid:
        rg_data = _http_get_json(f"release-group/{rg_mbid}", {"inc": "genres"})
        genres = sorted(rg_data.get("genres") or [], key=lambda g: -(g.get("count") or 0))
        names = [g.get("name") for g in genres[:_MAX_GENRES] if g.get("name")]
        genre = ", ".join(names) or None
    return {
        "mbid": mbid,
        "entity_type": "recording",
        "title": data.get("title"),
        "composer": _artist_credit(data),
        "disambiguation": data.get("disambiguation"),
        "variant": _recording_variant(data),
        "album": best.get("title") or rg.get("title"),
        "album_date": best.get("date") or data.get("first-release-date"),
        "release_group_mbid": rg_mbid,
        "genre": genre,
        "cover_url": _cover_url(rg_mbid),
    }


def fetch_entity(entity_type: EntityType, mbid: str) -> dict:
    """Full details of one entity for preview/apply.

    Work: the explicit composer relationship (lookup with inc=artist-rels); no
    album, genre or cover. Recording: see fetch_recording_details. The composer
    field of a Lemoncello score is a functional artist/composer field — these
    two sources must not be confused.
    """
    if entity_type == "recording":
        return fetch_recording_details(mbid)
    data = _http_get_json(f"work/{mbid}", {"inc": "artist-rels"})
    return {
        "mbid": mbid,
        "entity_type": "work",
        "title": data.get("title"),
        "composer": _work_composers(data),
        "disambiguation": None,
        "variant": None,
        "album": None,
        "album_date": None,
        "release_group_mbid": None,
        "genre": None,
        "cover_url": None,
    }
