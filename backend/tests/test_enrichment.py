"""M10: metadata enrichment — MusicBrainz search/preview/apply, field-preservation
rules, permissions, rate limiting and 503 handling (HTTP mocked at the
``musicbrainz._http_get_json`` seam; no real network)."""

import uuid

import httpx2
import pytest
from conftest import MUSICXML_BYTES

from lemoncello import musicbrainz
from lemoncello.config import settings
from lemoncello.musicbrainz import MusicBrainzError

WORK_SEARCH = {
    "count": 2,
    "works": [
        {"id": "w-1", "title": "Moonlight Sonata", "score": 100},
        {"id": "w-2", "title": "Sonata quasi una fantasia", "score": 80},
    ],
}
WORK_LOOKUP = {
    "id": "w-1",
    "title": "Moonlight Sonata",
    "relations": [
        {"type": "composer", "artist": {"name": "Ludwig van Beethoven"}},
        {"type": "dedication", "artist": {"name": "Countess Giulietta"}},
        {"type": "composer", "artist": {"name": "Ludwig van Beethoven"}},
    ],
}
WORK_NO_COMPOSER = {"id": "w-3", "title": "Anonymous Tune", "relations": []}
REC_SEARCH = {
    "count": 1,
    "recordings": [
        {
            "id": "r-1",
            "title": "Take Five",
            "score": 95,
            "artist-credit": [
                {
                    "name": "The Dave Brubeck Quartet",
                    "joinphrase": "",
                    "artist": {"name": "The Dave Brubeck Quartet"},
                }
            ],
        }
    ],
}
REC_LOOKUP = {
    "id": "r-1",
    "title": "Take Five",
    "artist-credit": [
        {"name": "Dave Brubeck", "joinphrase": " feat. ", "artist": {"name": "Dave Brubeck"}},
        {"name": "Paul Desmond", "joinphrase": "", "artist": {"name": "Paul Desmond"}},
    ],
}


def _mock_mb(monkeypatch, responses: dict) -> list:
    """Replace the HTTP seam. ``responses``: {path: payload dict | Exception}.
    Returns the recorded (path, params) calls."""
    calls = []

    def fake(path, params):
        calls.append((path, params))
        result = responses[path]
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(musicbrainz, "_http_get_json", fake)
    return calls


def _upload_score(client, headers, library_id) -> dict:
    r = client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": ("etude.musicxml", MUSICXML_BYTES, "application/xml")},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _patch_score(client, headers, score_id, **fields) -> dict:
    r = client.patch(f"/scores/{score_id}", json=fields, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def score(client, admin, library):
    """A ready MusicXML score; embedded metadata pre-fills title 'Etude in C'
    and composer 'Jane Composer'."""
    return _upload_score(client, admin["headers"], library["id"])


@pytest.fixture(autouse=True)
def _clear_mb_cache():
    """The response cache is process-global: keep tests isolated from each other."""
    musicbrainz._cache.clear()
    yield
    musicbrainz._cache.clear()


# --- search ---


def test_search_work_candidates(client, admin, score, monkeypatch):
    calls = _mock_mb(monkeypatch, {"work": WORK_SEARCH})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=moonlight&entity_type=work",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["entity_type"] == "work"
    assert body["query"] == "moonlight"
    assert body["candidates"][0] == {
        "mbid": "w-1",
        "entity_type": "work",
        "title": "Moonlight Sonata",
        "composer": None,  # Works expose the composer only on the lookup
        "score": 100,
    }
    assert len(body["candidates"]) == 2
    assert calls[0][0] == "work"
    assert calls[0][1]["query"] == "moonlight"


def test_search_defaults_to_work(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"work": WORK_SEARCH})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=moonlight", headers=admin["headers"]
    )
    assert r.status_code == 200, r.text
    assert r.json()["entity_type"] == "work"


def test_search_recording_includes_artist_credit(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"recording": REC_SEARCH})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=take+five&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    candidate = r.json()["candidates"][0]
    assert candidate["mbid"] == "r-1"
    assert candidate["entity_type"] == "recording"
    assert candidate["composer"] == "The Dave Brubeck Quartet"


def test_search_rejects_unknown_entity_type(client, admin, score):
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=x&entity_type=artist",
        headers=admin["headers"],
    )
    assert r.status_code == 422


# --- preview ---


def test_preview_work_shows_entity_type_and_field_actions(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], composer=None)
    _mock_mb(monkeypatch, {"work/w-1": WORK_LOOKUP})
    r = client.get(
        f"/scores/{score['id']}/enrichment/preview?mbid=w-1&entity_type=work",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["entity_type"] == "work"
    assert body["title"] == "Moonlight Sonata"
    # Only the explicit composer relationship counts (dedication ignored,
    # duplicate composer deduplicated).
    assert body["composer"] == "Ludwig van Beethoven"
    # Title is non-empty and differs: overwrite (needs confirmation).
    assert body["fields"]["title"] == {
        "current": "Etude in C",
        "proposed": "Moonlight Sonata",
        "action": "overwrite",
    }
    # Composer was emptied: fill.
    assert body["fields"]["composer"] == {
        "current": None,
        "proposed": "Ludwig van Beethoven",
        "action": "fill",
    }


def test_preview_recording_uses_artist_credit(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP})
    r = client.get(
        f"/scores/{score['id']}/enrichment/preview?mbid=r-1&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["entity_type"] == "recording"
    assert body["composer"] == "Dave Brubeck feat. Paul Desmond"


def test_preview_identical_values_are_same(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], title="Moonlight Sonata", composer=None)
    _mock_mb(monkeypatch, {"work/w-1": WORK_LOOKUP})
    r = client.get(
        f"/scores/{score['id']}/enrichment/preview?mbid=w-1&entity_type=work",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["fields"]["title"]["action"] == "same"


# --- apply ---


def test_apply_fills_empty_composer_and_preserves_everything_else(
    client, admin, score, monkeypatch
):
    _patch_score(
        client,
        admin["headers"],
        score["id"],
        composer=None,
        genre="Classical",
        instruments=["flute"],
    )
    _mock_mb(monkeypatch, {"work/w-1": WORK_LOOKUP})
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "w-1", "entity_type": "work", "apply_composer": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["composer"] == "Ludwig van Beethoven"
    # Untouched: title, genre, instruments, files — and no external link or
    # year value is added to the metadata.
    assert body["title"] == "Etude in C"
    assert body["genre"] == "Classical"
    assert body["instruments"] == ["flute"]
    assert len(body["source_files"]) == 1
    assert set(body["metadata"].keys()) == {"user_fields"}
    assert "composer" in body["metadata"]["user_fields"]
    # Persisted.
    assert (
        client.get(f"/scores/{score['id']}", headers=admin["headers"]).json()["composer"]
        == "Ludwig van Beethoven"
    )


def test_apply_overwrite_requires_explicit_confirmation(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"work/w-1": WORK_LOOKUP})
    # Title is non-empty ('Etude in C'): applying it without confirmation fails.
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "w-1", "entity_type": "work", "apply_title": True},
        headers=admin["headers"],
    )
    assert r.status_code == 409, r.text
    assert "title" in r.json()["detail"]
    assert (
        client.get(f"/scores/{score['id']}", headers=admin["headers"]).json()["title"]
        == "Etude in C"
    )
    # With the explicit confirmation, the overwrite goes through.
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={
            "mbid": "w-1",
            "entity_type": "work",
            "apply_title": True,
            "confirm_overwrite": True,
        },
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Moonlight Sonata"


def test_apply_same_value_is_a_noop(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], title="Moonlight Sonata")
    _mock_mb(monkeypatch, {"work/w-1": WORK_LOOKUP})
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "w-1", "entity_type": "work", "apply_title": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Moonlight Sonata"


def test_apply_without_selected_field_is_422(client, admin, score):
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "w-1", "entity_type": "work"},
        headers=admin["headers"],
    )
    assert r.status_code == 422


def test_apply_skips_fields_without_proposal(client, admin, score, monkeypatch):
    """A Work without a composer relationship proposes nothing for composer:
    applying it is a no-op, not an error and not an overwrite."""
    _patch_score(client, admin["headers"], score["id"], composer=None)
    _mock_mb(monkeypatch, {"work/w-3": WORK_NO_COMPOSER})
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "w-3", "entity_type": "work", "apply_composer": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["composer"] is None


def test_apply_recording_fills_artist_credit(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], composer=None)
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP})
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "r-1", "entity_type": "recording", "apply_composer": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["composer"] == "Dave Brubeck feat. Paul Desmond"


# --- permissions ---


def test_guest_gets_403_on_all_enrichment_endpoints(client, make_user, admin, library, score):
    guest = make_user(level="guest")
    for method, url, kwargs in (
        ("GET", f"/scores/{score['id']}/enrichment/search?query=x", {}),
        ("GET", f"/scores/{score['id']}/enrichment/preview?mbid=w-1", {}),
        (
            "POST",
            f"/scores/{score['id']}/enrichment/apply",
            {"json": {"mbid": "w-1", "entity_type": "work", "apply_title": True}},
        ),
    ):
        r = client.request(method, url, headers=guest["headers"], **kwargs)
        assert r.status_code == 403, (method, url, r.text)


def test_standard_user_can_enrich(client, make_user, admin, library, score, monkeypatch):
    standard = make_user(level="standard")
    _mock_mb(monkeypatch, {"work": WORK_SEARCH})
    r = client.get(f"/scores/{score['id']}/enrichment/search?query=x", headers=standard["headers"])
    assert r.status_code == 200, r.text


def test_restricted_library_without_grant_gets_403(
    client, make_user, admin, library, score, monkeypatch
):
    standard = make_user(level="standard")
    r = client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    _mock_mb(monkeypatch, {"work": WORK_SEARCH})
    r = client.get(f"/scores/{score['id']}/enrichment/search?query=x", headers=standard["headers"])
    assert r.status_code == 403


def test_unknown_score_gets_404(client, admin):
    r = client.get(f"/scores/{uuid.uuid4()}/enrichment/search?query=x", headers=admin["headers"])
    assert r.status_code == 404


# --- MusicBrainz API constraints ---


def test_throttle_enforces_min_interval_between_requests(monkeypatch):
    sleeps = []
    clock = {"now": 100.0}
    monkeypatch.setattr(musicbrainz, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(musicbrainz, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(musicbrainz, "_last_request_at", 100.0)

    musicbrainz._throttle()  # 0 s elapsed: wait the full interval
    clock["now"] = 100.5
    musicbrainz._throttle()  # 0.5 s elapsed: wait the remainder
    clock["now"] = 102.0
    musicbrainz._throttle()  # interval elapsed: no wait

    assert sleeps == [pytest.approx(1.1), pytest.approx(0.6)]


class _FakeResp:
    def __init__(self, status_code, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}

    def json(self):
        return self._payload


def test_http_get_json_sends_contactable_user_agent_and_fmt(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    captured = {}

    def fake_get(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return _FakeResp(200, {"works": []})

    monkeypatch.setattr(musicbrainz.httpx2, "get", fake_get)
    assert musicbrainz._http_get_json("work", {"query": "x"}) == {"works": []}
    assert captured["url"] == "https://musicbrainz.org/ws/2/work"
    assert captured["params"]["fmt"] == "json"
    assert captured["params"]["query"] == "x"
    ua = captured["headers"]["User-Agent"]
    assert ua.startswith("Lemoncello/")
    assert "https://github.com/Bylos/lemoncello" in ua


def test_http_get_json_maps_503_to_busy_error(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    monkeypatch.setattr(settings, "musicbrainz_max_attempts", 1)
    http_calls = []
    monkeypatch.setattr(
        musicbrainz.httpx2,
        "get",
        lambda *a, **k: (
            http_calls.append(1)
            or _FakeResp(503, {"error": "The MusicBrainz web server is currently busy."})
        ),
    )
    with pytest.raises(MusicBrainzError) as exc:
        musicbrainz._http_get_json("work", {"query": "x"})
    assert exc.value.status_code == 503
    assert "busy" in str(exc.value)
    assert "currently busy" in str(exc.value)  # MusicBrainz's own message
    assert len(http_calls) == 1  # single attempt: no retry
    assert musicbrainz._cache == {}  # failures are never cached


def test_retry_on_503_then_success(monkeypatch):
    """A transient 503 (load shedding) is retried with backoff until success."""
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    sleeps = []
    monkeypatch.setattr(musicbrainz, "sleep", lambda s: sleeps.append(s))
    responses = iter(
        [
            _FakeResp(503, {"error": "busy"}, {"retry-after": "1"}),
            _FakeResp(503, {"error": "busy"}, {"retry-after": "1"}),
            _FakeResp(200, {"works": [{"id": "w-1", "title": "T"}]}),
        ]
    )
    http_calls = []
    monkeypatch.setattr(
        musicbrainz.httpx2, "get", lambda *a, **k: http_calls.append(1) or next(responses)
    )
    data = musicbrainz._http_get_json("work", {"query": "x"})
    assert data == {"works": [{"id": "w-1", "title": "T"}]}
    assert len(http_calls) == 3
    # Backoff: max(retry-after=1, 1.1 * 2^(attempt-1)) → 1.1 s then 2.2 s.
    assert sleeps == [pytest.approx(1.1), pytest.approx(2.2)]


def test_retry_exhaustion_raises_after_max_attempts(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    monkeypatch.setattr(settings, "musicbrainz_max_attempts", 3)
    sleeps = []
    monkeypatch.setattr(musicbrainz, "sleep", lambda s: sleeps.append(s))
    http_calls = []
    monkeypatch.setattr(
        musicbrainz.httpx2,
        "get",
        lambda *a, **k: http_calls.append(1) or _FakeResp(503, {"error": "busy"}),
    )
    with pytest.raises(MusicBrainzError) as exc:
        musicbrainz._http_get_json("work", {"query": "x"})
    assert exc.value.status_code == 503
    assert "retried 3 times" in str(exc.value)
    assert len(http_calls) == 3
    assert len(sleeps) == 2  # no wait after the final attempt
    assert musicbrainz._cache == {}


def test_http_get_json_maps_transport_error_to_502(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)

    def boom(*a, **k):
        raise httpx2.ConnectError("connection refused")

    monkeypatch.setattr(musicbrainz.httpx2, "get", boom)
    with pytest.raises(MusicBrainzError) as exc:
        musicbrainz._http_get_json("work", {"query": "x"})
    assert exc.value.status_code == 502


def test_http_get_json_maps_bad_query_to_422(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    monkeypatch.setattr(musicbrainz.httpx2, "get", lambda *a, **k: _FakeResp(400))
    with pytest.raises(MusicBrainzError) as exc:
        musicbrainz._http_get_json("work", {"query": "x"})
    assert exc.value.status_code == 422


def test_endpoints_surface_musicbrainz_errors(client, admin, score, monkeypatch):
    _mock_mb(
        monkeypatch,
        {"work": MusicBrainzError("MusicBrainz is temporarily unavailable", status_code=503)},
    )
    r = client.get(f"/scores/{score['id']}/enrichment/search?query=x", headers=admin["headers"])
    assert r.status_code == 503
    assert "unavailable" in r.json()["detail"]

    _mock_mb(monkeypatch, {"work": MusicBrainzError("Cannot reach MusicBrainz")})
    r = client.get(f"/scores/{score['id']}/enrichment/search?query=x", headers=admin["headers"])
    assert r.status_code == 502


# --- response cache (rate-limit relief) ---


def test_cache_serves_repeat_calls_without_new_http_request(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    http_calls = []

    def fake_get(url, **kwargs):
        http_calls.append(url)
        return _FakeResp(200, {"works": [{"id": "w-1", "title": "T"}]})

    monkeypatch.setattr(musicbrainz.httpx2, "get", fake_get)
    first = musicbrainz._http_get_json("work", {"query": "x", "limit": 10})
    second = musicbrainz._http_get_json("work", {"query": "x", "limit": 10})
    assert first == second == {"works": [{"id": "w-1", "title": "T"}]}
    assert len(http_calls) == 1
    # A different query is a different cache key: new request.
    musicbrainz._http_get_json("work", {"query": "y", "limit": 10})
    assert len(http_calls) == 2


def test_cache_expires_after_ttl(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    clock = {"now": 1000.0}
    monkeypatch.setattr(musicbrainz, "monotonic", lambda: clock["now"])
    http_calls = []
    monkeypatch.setattr(
        musicbrainz.httpx2, "get", lambda url, **k: http_calls.append(url) or _FakeResp(200, {})
    )
    musicbrainz._http_get_json("work/w-1", {"inc": "artist-rels"})
    clock["now"] += 100  # within the default 3600 s TTL: cache hit
    musicbrainz._http_get_json("work/w-1", {"inc": "artist-rels"})
    assert len(http_calls) == 1
    clock["now"] += 3600  # past the TTL: refetch
    musicbrainz._http_get_json("work/w-1", {"inc": "artist-rels"})
    assert len(http_calls) == 2


def test_cache_disabled_when_ttl_zero(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    monkeypatch.setattr(settings, "musicbrainz_cache_ttl_seconds", 0)
    http_calls = []
    monkeypatch.setattr(
        musicbrainz.httpx2, "get", lambda url, **k: http_calls.append(url) or _FakeResp(200, {})
    )
    musicbrainz._http_get_json("work", {"query": "x"})
    musicbrainz._http_get_json("work", {"query": "x"})
    assert len(http_calls) == 2


def test_preview_then_apply_hits_musicbrainz_only_once_per_entity(
    client, admin, score, monkeypatch
):
    """The user flow that used to burn the rate limit: search (1 call), preview
    a candidate (1 lookup), apply (re-lookup) — the apply is served from the
    cache, so the whole flow costs 2 HTTP requests instead of 3, and re-clicking
    the same candidate costs 0."""
    _patch_score(client, admin["headers"], score["id"], composer=None)
    monkeypatch.setattr(musicbrainz, "_throttle", lambda: None)
    http_calls = []

    def fake_get(url, **kwargs):
        http_calls.append(url)
        if url.endswith("/work"):
            return _FakeResp(200, WORK_SEARCH)
        return _FakeResp(200, WORK_LOOKUP)

    monkeypatch.setattr(musicbrainz.httpx2, "get", fake_get)
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=x&entity_type=work",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    for _ in range(2):  # re-clicking the same candidate: cached
        r = client.get(
            f"/scores/{score['id']}/enrichment/preview?mbid=w-1&entity_type=work",
            headers=admin["headers"],
        )
        assert r.status_code == 200, r.text
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "w-1", "entity_type": "work", "apply_composer": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["composer"] == "Ludwig van Beethoven"
    # 1 search + 1 entity lookup; the second preview and the apply are cached.
    assert len(http_calls) == 2
