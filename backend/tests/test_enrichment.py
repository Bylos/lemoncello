"""M10: metadata enrichment — MusicBrainz search using all known song metadata
(user fields + metadata extracted from the original file), results sorted by
artist then recording with variant tags, preview/apply of title/composer/genre
+ album cover, field preservation rules, permissions, rate limiting, 503 retry
and response cache (HTTP mocked at the ``musicbrainz._http_get_json`` seam; no
real network)."""

import uuid

import httpx2
import pytest
from conftest import MUSICXML_BYTES, PNG_1PX
from fastapi import HTTPException

from lemoncello import musicbrainz
from lemoncello.config import settings
from lemoncello.db import SessionLocal
from lemoncello.models import Score
from lemoncello.musicbrainz import MusicBrainzError
from lemoncello.routers import enrichment as enrichment_router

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

_QUARTET_CREDIT = [
    {
        "name": "The Dave Brubeck Quartet",
        "joinphrase": "",
        "artist": {"id": "a-1", "name": "The Dave Brubeck Quartet"},
    }
]


def _credit(name, mbid):
    return [{"name": name, "joinphrase": "", "artist": {"id": mbid, "name": name}}]


def _rec(mbid, score, releases, disambiguation=None, title="Take Five", credit=None):
    item = {
        "id": mbid,
        "title": title,
        "score": score,
        "artist-credit": credit or _QUARTET_CREDIT,
        "releases": releases,
    }
    if disambiguation:
        item["disambiguation"] = disambiguation
    return item


def _rel(rel_id, title, date, rg_id, rg_title, primary, secondary=None, status="Official"):
    rg = {"id": rg_id, "title": rg_title, "primary-type": primary}
    if secondary:
        rg["secondary-types"] = secondary
    return {
        "id": rel_id,
        "title": title,
        "status": status,
        "date": date,
        "release-group": rg,
    }


# Four versions of the same title by the same artist: the original album take,
# a single version, a live take (keyword in the disambiguation) and a remix
# (secondary type on the release-group).
REC_SEARCH = {
    "count": 4,
    "recordings": [
        _rec(
            "r-3",
            80,
            [
                _rel(
                    "rel-3",
                    "Take Five Remixed",
                    "2020",
                    "rg-3",
                    "Take Five Remixed",
                    "Single",
                    ["Remix"],
                )
            ],
        ),
        _rec("r-1", 100, [_rel("rel-1", "Time Out", "1959", "rg-1", "Time Out", "Album")]),
        _rec(
            "r-2",
            90,
            [_rel("rel-2", "Live at Home", "1964", "rg-2", "Live at Home", "Album", ["Live"])],
            disambiguation="live at the Playboy Club",
        ),
        _rec("r-4", 70, [_rel("rel-4", "Take Five", "1961", "rg-4", "Take Five", "Single")]),
    ],
}
REC_LOOKUP = {
    "id": "r-1",
    "title": "Take Five",
    "artist-credit": [
        {
            "name": "Dave Brubeck",
            "joinphrase": " feat. ",
            "artist": {"id": "a-1", "name": "Dave Brubeck"},
        },
        {"name": "Paul Desmond", "joinphrase": "", "artist": {"id": "a-2", "name": "Paul Desmond"}},
    ],
    "releases": [_rel("rel-1", "Time Out", "1959", "rg-1", "Time Out", "Album")],
}
REC_NO_RELEASE = {
    "id": "r-9",
    "title": "Obscure Tune",
    "artist-credit": _QUARTET_CREDIT,
    "releases": [],
}

# Two artists, deliberately unordered in the raw payload: the API must sort by
# artist, then variant type (Album first), then year ascending within each
# type. Scores and titles are chosen so the old (artist, title, variant, score)
# key would order them differently.
REC_SEARCH_MULTI = {
    "count": 4,
    "recordings": [
        _rec(
            "b-1",
            100,
            [_rel("rel-b1", "Take Five", "1961", "rg-b1", "Take Five", "Single")],
            credit=_credit("Beta Band", "ab-1"),
        ),
        # « Blue Rondo » sorts before « Take Five » as a title, but it is a
        # live take: the Album versions must come first within the artist.
        _rec(
            "a-2",
            100,
            [_rel("rel-a2", "Live at Home", "1964", "rg-a2", "Live at Home", "Album", ["Live"])],
            disambiguation="live in Tokyo",
            title="Blue Rondo",
            credit=_credit("Alpha Band", "aa-1"),
        ),
        _rec(
            "a-1",
            90,
            [_rel("rel-a1", "Time Out", "1961", "rg-a1", "Time Out", "Album")],
            credit=_credit("Alpha Band", "aa-1"),
        ),
        # Same title as a-1 but older (1959) and lower score: year ascending
        # within the Album type must put it first.
        _rec(
            "a-3",
            80,
            [_rel("rel-a3", "Time Out", "1959", "rg-a3", "Time Out", "Album")],
            credit=_credit("Alpha Band", "aa-1"),
        ),
    ],
}
RG_LOOKUP = {
    "id": "rg-1",
    "title": "Time Out",
    "primary-type": "Album",
    "genres": [
        {"name": "swing", "count": 1},
        {"name": "jazz", "count": 10},
        {"name": "bebop", "count": 2},
        {"name": "cool jazz", "count": 5},
    ],
}
RG_NO_GENRE = {"id": "rg-1", "title": "Time Out", "primary-type": "Album", "genres": []}

COVER_URL = "https://coverartarchive.org/release-group/rg-1/front-500"
GENRE = "jazz, cool jazz, bebop"  # top 3 by count


def _mock_mb(monkeypatch, responses: dict) -> list:
    """Replace the HTTP seam. ``responses`` maps a path — or a (path, query)
    pair for query-specific answers — to a payload dict or an Exception.
    Returns the recorded (path, params) calls; unexpected calls raise KeyError."""
    calls = []

    def fake(path, params):
        calls.append((path, params))
        key = (path, params.get("query"))
        if params.get("offset"):
            key = key + (params["offset"],)
        if key in responses:
            result = responses[key]
        elif path in responses:
            result = responses[path]
        else:
            raise KeyError(f"unexpected MusicBrainz call: {key}")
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


def _set_extracted_composer(score_id, composer) -> None:
    """Write metadata.extracted.composer directly — what the conversion worker
    stores after reading the original file."""
    db = SessionLocal()
    try:
        row = db.get(Score, uuid.UUID(score_id))
        metadata = dict(row.metadata_json or {})
        extracted = dict(metadata.get("extracted") or {})
        extracted["composer"] = composer
        metadata["extracted"] = extracted
        row.metadata_json = metadata
        db.commit()
    finally:
        db.close()


def _set_custom_thumbnail(client, headers, score_id) -> None:
    r = client.put(
        f"/scores/{score_id}/thumbnail",
        files={"file": ("cover.png", PNG_1PX, "image/png")},
        headers=headers,
    )
    assert r.status_code == 200, r.text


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


# --- recording search: all known metadata, artist resolution, fallbacks ---

# What the fuzzy artist search returns for the fixture score's composer.
ARTIST_RESOLVED = {
    "count": 1,
    "artists": [{"id": "a-9", "name": "Jane Composer", "score": 100}],
}


def test_search_recordings_uses_all_known_metadata(client, admin, score, monkeypatch):
    """The score fixture's composer ('Jane Composer') was pre-filled from the
    file's embedded metadata at upload: it is resolved to its MBID through the
    fuzzy artist search, then constrains the recording search via arid."""
    calls = _mock_mb(monkeypatch, {"artist": ARTIST_RESOLVED, "recording": REC_SEARCH})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=take+five&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    # Step 1: fuzzy artist resolution — free text, not a phrase query (a
    # phrase would need the exact punctuation of the MusicBrainz artist name).
    assert calls[0][0] == "artist"
    assert calls[0][1]["query"] == "Jane Composer"
    # Step 2: arid-constrained recording search, official releases only,
    # wide fetch window.
    assert calls[1][0] == "recording"
    assert calls[1][1]["query"] == 'recording:"take five" AND arid:a-9 AND status:Official'
    assert calls[1][1]["limit"] == 100
    body = r.json()
    assert body["artist_filter"] == "Jane Composer"  # canonical resolved name
    candidates = body["candidates"]
    # Same artist, same title: original album take first, then single, live,
    # remix (variant rank at equal artist+title).
    assert [c["mbid"] for c in candidates] == ["r-1", "r-4", "r-2", "r-3"]
    assert [c["variant"] for c in candidates] == ["album", "single", "live", "remix"]
    first = candidates[0]
    assert first["title"] == "Take Five"
    assert first["composer"] == "The Dave Brubeck Quartet"
    assert first["artist_mbid"] == "a-1"
    assert first["album"] == "Time Out"
    assert first["album_date"] == "1959"
    assert candidates[2]["disambiguation"] == "live at the Playboy Club"


def test_search_recordings_comma_split_title_and_artist_hint(client, admin, score, monkeypatch):
    """« title, artist » typed in the search field: only the title enters the
    exact phrase (an artist name inside the phrase would match nothing), and
    the hint after the comma is resolved first — before the stored composer."""
    calls = _mock_mb(
        monkeypatch,
        {
            "artist": {
                "count": 1,
                "artists": [{"id": "a-1", "name": "blink‐182", "score": 100}],
            },
            "recording": REC_SEARCH,
        },
    )
    r = client.get(
        f"/scores/{score['id']}/enrichment/search"
        "?query=All%20the%20small%20things,%20blink%20182&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert calls[0][0] == "artist"
    assert calls[0][1]["query"] == "blink 182"  # the hint, as free text
    assert calls[1][1]["query"] == (
        'recording:"All the small things" AND arid:a-1 AND status:Official'
    )
    assert r.json()["artist_filter"] == "blink‐182"


def test_search_recordings_falls_back_to_extracted_composer(client, admin, score, monkeypatch):
    """User cleared the composer field: the composer extracted from the
    original file (metadata.extracted, written by the conversion worker) is
    resolved and used as the artist constraint."""
    _patch_score(client, admin["headers"], score["id"], composer=None)
    _set_extracted_composer(score["id"], "File Composer")
    calls = _mock_mb(
        monkeypatch,
        {
            "artist": {
                "count": 1,
                "artists": [{"id": "a-9", "name": "File Composer", "score": 100}],
            },
            "recording": REC_SEARCH,
        },
    )
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=take+five&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert calls[0][1]["query"] == "File Composer"
    assert calls[1][1]["query"] == 'recording:"take five" AND arid:a-9 AND status:Official'
    assert r.json()["artist_filter"] == "File Composer"


def test_search_recordings_without_known_artist(client, admin, score, monkeypatch):
    """No user composer and nothing extracted: plain title search, no artist
    resolution call at all."""
    _patch_score(client, admin["headers"], score["id"], composer=None)
    calls = _mock_mb(monkeypatch, {"recording": REC_SEARCH})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=take+five&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert len(calls) == 1  # no artist endpoint call, single fetch page
    assert calls[0][1]["query"] == 'recording:"take five" AND status:Official'
    assert r.json()["artist_filter"] is None
    assert r.json()["candidates"][0]["mbid"] == "r-1"


def test_search_recordings_fallback_when_artist_unresolved(client, admin, score, monkeypatch):
    """The fuzzy artist search returns nothing: fall back to the title alone."""
    calls = _mock_mb(
        monkeypatch,
        {"artist": {"count": 0, "artists": []}, "recording": REC_SEARCH},
    )
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=take+five&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert calls[0][0] == "artist"
    assert calls[1][1]["query"] == 'recording:"take five" AND status:Official'  # no arid
    assert r.json()["artist_filter"] is None
    assert r.json()["candidates"][0]["mbid"] == "r-1"


def test_search_recordings_arid_empty_falls_back_to_title_only(client, admin, score, monkeypatch):
    """The artist resolves but has no matching recording: the title-only
    fallback runs (and wins over the free-text last resort)."""
    calls = _mock_mb(
        monkeypatch,
        {
            "artist": ARTIST_RESOLVED,
            ("recording", 'recording:"take five" AND arid:a-9 AND status:Official'): {
                "count": 0,
                "recordings": [],
            },
            ("recording", 'recording:"take five" AND status:Official'): REC_SEARCH,
        },
    )
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=take+five&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    queries = [c[1]["query"] for c in calls if c[0] == "recording"]
    assert queries == [
        'recording:"take five" AND arid:a-9 AND status:Official',
        'recording:"take five" AND status:Official',
    ]
    assert r.json()["artist_filter"] is None
    assert r.json()["candidates"][0]["mbid"] == "r-1"


def test_search_recordings_fallback_to_free_text(client, admin, score, monkeypatch):
    """Title-only returns nothing either: last resort is the full input as
    free text (no field constraint)."""
    _patch_score(client, admin["headers"], score["id"], composer=None)
    calls = _mock_mb(
        monkeypatch,
        {
            ("recording", 'recording:"take five" AND status:Official'): {
                "count": 0,
                "recordings": [],
            },
            ("recording", "take five AND status:Official"): REC_SEARCH,
        },
    )
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=take+five&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    queries = [c[1]["query"] for c in calls if c[0] == "recording"]
    assert queries == ['recording:"take five" AND status:Official', "take five AND status:Official"]
    assert r.json()["artist_filter"] is None
    assert r.json()["candidates"][0]["mbid"] == "r-1"


def test_search_recordings_paginates_beyond_first_window(client, admin, score, monkeypatch):
    """A prolific artist can have more official matches than one fetch window
    (100): the search pages through offsets until the match count is covered,
    so a relevant take is not missed just because it sits past the first page."""

    def live_take(i):
        return _rec(
            f"live-{i}",
            100,
            [
                _rel(
                    f"rel-live-{i}",
                    "Bootleg Live",
                    "2020",
                    f"rg-live-{i}",
                    "Bootleg Live",
                    "Album",
                    ["Live"],
                )
            ],
            disambiguation="live recording",
        )

    query = 'recording:"take five" AND arid:a-9 AND status:Official'
    album_take = _rec(
        "r-album",
        60,
        [_rel("rel-album", "Original Album", "1997", "rg-album", "Original Album", "Album")],
    )
    calls = _mock_mb(
        monkeypatch,
        {
            "artist": ARTIST_RESOLVED,
            ("recording", query): {"count": 150, "recordings": [live_take(i) for i in range(100)]},
            ("recording", query, 100): {
                "count": 150,
                "recordings": [album_take] + [live_take(100 + i) for i in range(49)],
            },
        },
    )
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=take+five&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    recording_calls = [c for c in calls if c[0] == "recording"]
    assert len(recording_calls) == 2
    assert recording_calls[1][1]["offset"] == 100
    # The album take from the second page outranks every live take of page one.
    assert r.json()["candidates"][0]["mbid"] == "r-album"


def test_search_recordings_sorted_by_artist_then_type_then_year(client, admin, score, monkeypatch):
    """Results are grouped by artist (case-insensitive); within an artist the
    Album versions come first, then each type is ordered by year ascending —
    whatever order MusicBrainz returned, and whatever the titles/scores."""
    _mock_mb(monkeypatch, {"artist": ARTIST_RESOLVED, "recording": REC_SEARCH_MULTI})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=x&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    candidates = r.json()["candidates"]
    # Alpha Band before Beta Band. Within Alpha Band: the two Album takes
    # first — a-3 (1959) before a-1 (1961) by year, despite a lower score —
    # then the live take a-2, although its title « Blue Rondo » sorts before
    # « Take Five » and its score is the highest.
    assert [c["mbid"] for c in candidates] == ["a-3", "a-1", "a-2", "b-1"]
    assert [c["composer"] for c in candidates] == [
        "Alpha Band",
        "Alpha Band",
        "Alpha Band",
        "Beta Band",
    ]


def test_search_recordings_within_type_sorted_by_year_ascending(client, admin, score, monkeypatch):
    """Within one type, the oldest year comes first — even against a higher
    match score — and an unknown year sorts last."""
    multi = {
        "count": 3,
        "recordings": [
            _rec(
                "y-1",
                100,
                [_rel("rel-y1", "Greatest Hits", "2005", "rg-y1", "Greatest Hits", "Album")],
            ),
            _rec(
                "y-2",
                60,
                [_rel("rel-y2", "Time Out", "1959", "rg-y2", "Time Out", "Album")],
            ),
            _rec(
                "y-3",
                100,
                [_rel("rel-y3", "Time Out", None, "rg-y3", "Time Out", "Album")],
            ),
        ],
    }
    _mock_mb(monkeypatch, {"artist": ARTIST_RESOLVED, "recording": multi})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=x&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    # All three are clean Album takes of the same title by the same artist:
    # 1959 first (despite the lowest score), then 2005, then the unknown year.
    assert [c["mbid"] for c in r.json()["candidates"]] == ["y-2", "y-1", "y-3"]


def test_search_recordings_returns_at_most_10(client, admin, score, monkeypatch):
    many = {
        "count": 12,
        "recordings": [
            _rec(
                f"r-{i}",
                100 - i,
                [_rel(f"rel-{i}", "Time Out", "1959", f"rg-{i}", "Time Out", "Album")],
            )
            for i in range(12)
        ],
    }
    _mock_mb(monkeypatch, {"artist": ARTIST_RESOLVED, "recording": many})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=x&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["candidates"]) == 10


def test_search_recordings_groups_credit_variants_of_one_artist(client, admin, score, monkeypatch):
    """Credit strings of the same artist (« Blink 182 » with a space,
    « blink-182 » with an ASCII hyphen, « blink‐182 » with a U+2010 hyphen)
    must form ONE group: otherwise the space variant sorts first as a plain
    string and pushes its compilations ahead of the original album takes."""
    multi = {
        "count": 3,
        "recordings": [
            _rec(
                "c-1",
                90,
                [
                    _rel(
                        "rel-c1",
                        "Greatest Hits",
                        "2005",
                        "rg-c1",
                        "Greatest Hits",
                        "Album",
                        ["Compilation"],
                    )
                ],
                title="All the Small Things",
                credit=_credit("Blink 182", "ab-1"),
            ),
            _rec(
                "c-2",
                80,
                [
                    _rel(
                        "rel-c2",
                        "Enema of the State",
                        "1999",
                        "rg-c2",
                        "Enema of the State",
                        "Album",
                    )
                ],
                title="All the Small Things",
                credit=_credit("blink‐182", "ab-1"),
            ),
            _rec(
                "c-3",
                70,
                [
                    _rel(
                        "rel-c3",
                        "Enema of the State",
                        "1999",
                        "rg-c3",
                        "Enema of the State",
                        "Album",
                    )
                ],
                title="All the Small Things",
                credit=_credit("blink-182", "ab-1"),
            ),
        ],
    }
    _mock_mb(monkeypatch, {"artist": ARTIST_RESOLVED, "recording": multi})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=x&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    candidates = r.json()["candidates"]
    # One artist group: the album takes (variant rank 0) first — c-2 before
    # c-3 on match score — then the compilation, whatever its credit string.
    assert [c["mbid"] for c in candidates] == ["c-2", "c-3", "c-1"]


def test_search_rejects_unknown_entity_type(client, admin, score):
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=x&entity_type=artist",
        headers=admin["headers"],
    )
    assert r.status_code == 422


# --- variant classification (unit) ---


def test_variant_keywords_win_over_release_types():
    # A live take sitting on a clean-looking album release is still live.
    item = _rec(
        "r-x",
        1,
        [_rel("rel-x", "Time Out", "1959", "rg-x", "Time Out", "Album")],
        disambiguation="live in Tokyo",
    )
    assert musicbrainz._recording_variant(item) == "live"
    item = _rec(
        "r-x",
        1,
        [_rel("rel-x", "Time Out", "1959", "rg-x", "Time Out", "Album")],
        title="Take Five (Remix)",
    )
    assert musicbrainz._recording_variant(item) == "remix"


def test_variant_stereo_mix_is_not_a_remix():
    """Whole-word matching: 'stereo mix' must not read as a remix."""
    item = _rec(
        "r-x",
        1,
        [_rel("rel-x", "Time Out", "1959", "rg-x", "Time Out", "Album")],
        disambiguation="2019 stereo mix, Dolby Atmos mix",
    )
    assert musicbrainz._recording_variant(item) == "album"


def test_variant_from_release_group_types():
    assert (
        musicbrainz._recording_variant(
            _rec("r-x", 1, [_rel("rel-x", "T", "2020", "rg-x", "T", "Album")])
        )
        == "album"
    )
    assert (
        musicbrainz._recording_variant(
            _rec("r-x", 1, [_rel("rel-x", "T", "2020", "rg-x", "T", "Album", ["Compilation"])])
        )
        == "compilation"
    )
    assert (
        musicbrainz._recording_variant(
            _rec("r-x", 1, [_rel("rel-x", "T", "2020", "rg-x", "T", "Album", ["Live"])])
        )
        == "live"
    )
    assert (
        musicbrainz._recording_variant(
            _rec("r-x", 1, [_rel("rel-x", "T", "2020", "rg-x", "T", "Single")])
        )
        == "single"
    )
    assert musicbrainz._recording_variant(_rec("r-x", 1, [])) == "other"


# --- work search & preview (classical flow, unchanged shape + genre row) ---


def test_search_work_candidates(client, admin, score, monkeypatch):
    calls = _mock_mb(monkeypatch, {"work": WORK_SEARCH})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=moonlight&entity_type=work",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["entity_type"] == "work"
    assert body["candidates"][0] == {
        "mbid": "w-1",
        "entity_type": "work",
        "title": "Moonlight Sonata",
        "composer": None,  # Works expose the composer only on the lookup
        "artist_mbid": None,
        "disambiguation": None,
        "variant": None,
        "album": None,
        "album_date": None,
        "score": 100,
    }
    assert len(body["candidates"]) == 2
    assert calls[0][0] == "work"
    assert calls[0][1]["query"] == "moonlight"  # verbatim query for Works


def test_search_defaults_to_work(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"work": WORK_SEARCH})
    r = client.get(
        f"/scores/{score['id']}/enrichment/search?query=moonlight", headers=admin["headers"]
    )
    assert r.status_code == 200, r.text
    assert r.json()["entity_type"] == "work"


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
    assert body["cover_action"] is None  # no cover for Works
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
    # Works propose no genre.
    assert body["fields"]["genre"]["action"] == "none"


def test_preview_identical_values_are_same(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], title="Moonlight Sonata", composer=None)
    _mock_mb(monkeypatch, {"work/w-1": WORK_LOOKUP})
    r = client.get(
        f"/scores/{score['id']}/enrichment/preview?mbid=w-1&entity_type=work",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["fields"]["title"]["action"] == "same"


# --- recording preview: album, genre, cover ---


def test_preview_recording_shows_album_genre_and_cover(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], composer=None, genre=None)
    calls = _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_LOOKUP})
    r = client.get(
        f"/scores/{score['id']}/enrichment/preview?mbid=r-1&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["entity_type"] == "recording"
    assert body["composer"] == "Dave Brubeck feat. Paul Desmond"  # joinphrases kept
    assert body["variant"] == "album"
    assert body["album"] == "Time Out"
    assert body["album_date"] == "1959"
    assert body["genre"] == GENRE  # top 3 release-group genres by count
    assert body["cover_url"] == COVER_URL
    assert body["cover_action"] == "fill"  # no custom thumbnail yet
    assert body["fields"]["genre"] == {
        "current": None,
        "proposed": GENRE,
        "action": "fill",
    }
    assert body["fields"]["composer"]["action"] == "fill"
    paths = [c[0] for c in calls]
    assert paths == ["recording/r-1", "release-group/rg-1"]
    assert calls[0][1]["inc"] == "artists+releases+release-groups"
    assert calls[1][1]["inc"] == "genres"


def test_preview_recording_cover_action_overwrite_with_custom_thumbnail(
    client, admin, score, monkeypatch
):
    _set_custom_thumbnail(client, admin["headers"], score["id"])
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_LOOKUP})
    r = client.get(
        f"/scores/{score['id']}/enrichment/preview?mbid=r-1&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["cover_action"] == "overwrite"


def test_preview_recording_without_release_has_no_genre_no_cover(client, admin, score, monkeypatch):
    calls = _mock_mb(monkeypatch, {"recording/r-9": REC_NO_RELEASE})
    r = client.get(
        f"/scores/{score['id']}/enrichment/preview?mbid=r-9&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["album"] is None
    assert body["genre"] is None
    assert body["cover_url"] is None
    assert body["cover_action"] == "none"
    assert body["fields"]["genre"]["action"] == "none"
    assert [c[0] for c in calls] == ["recording/r-9"]  # no release-group lookup


def test_preview_recording_with_empty_genres(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_NO_GENRE})
    r = client.get(
        f"/scores/{score['id']}/enrichment/preview?mbid=r-1&entity_type=recording",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["genre"] is None
    assert body["fields"]["genre"]["action"] == "none"
    assert body["cover_url"] == COVER_URL  # cover is independent of genres


# --- apply (work flow) ---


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
    assert body["notes"] == []
    updated = body["score"]
    assert updated["composer"] == "Ludwig van Beethoven"
    # Untouched: title, genre, instruments, files — and no external link or
    # year value is added to the metadata.
    assert updated["title"] == "Etude in C"
    assert updated["genre"] == "Classical"
    assert updated["instruments"] == ["flute"]
    assert len(updated["source_files"]) == 1
    assert set(updated["metadata"].keys()) == {"user_fields"}
    assert "composer" in updated["metadata"]["user_fields"]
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
    assert r.json()["score"]["title"] == "Moonlight Sonata"


def test_apply_same_value_is_a_noop(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], title="Moonlight Sonata")
    _mock_mb(monkeypatch, {"work/w-1": WORK_LOOKUP})
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "w-1", "entity_type": "work", "apply_title": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["score"]["title"] == "Moonlight Sonata"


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
    assert r.json()["score"]["composer"] is None


# --- apply (recording flow): genre and cover ---


def test_apply_recording_fills_artist_credit(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], composer=None)
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_LOOKUP})
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "r-1", "entity_type": "recording", "apply_composer": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["score"]["composer"] == "Dave Brubeck feat. Paul Desmond"


def test_apply_recording_fills_empty_genre(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], genre=None)
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_LOOKUP})
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "r-1", "entity_type": "recording", "apply_genre": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["score"]["genre"] == GENRE
    assert body["notes"] == []
    assert "genre" in body["score"]["metadata"]["user_fields"]


def test_apply_genre_overwrite_requires_confirmation(client, admin, score, monkeypatch):
    _patch_score(client, admin["headers"], score["id"], genre="Classical")
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_LOOKUP})
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "r-1", "entity_type": "recording", "apply_genre": True},
        headers=admin["headers"],
    )
    assert r.status_code == 409, r.text
    assert "genre" in r.json()["detail"]
    assert (
        client.get(f"/scores/{score['id']}", headers=admin["headers"]).json()["genre"]
        == "Classical"
    )
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={
            "mbid": "r-1",
            "entity_type": "recording",
            "apply_genre": True,
            "confirm_overwrite": True,
        },
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["score"]["genre"] == GENRE


def test_apply_cover_fetches_the_cover_art(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_LOOKUP})
    fetches = []
    monkeypatch.setattr(
        enrichment_router,
        "fetch_url_thumbnail",
        lambda db, sc, url, label: fetches.append((url, label)),
    )
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "r-1", "entity_type": "recording", "apply_cover": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["notes"] == []
    assert fetches == [(COVER_URL, "coverartarchive:rg-1")]


def test_apply_cover_without_cover_returns_a_note(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"recording/r-9": REC_NO_RELEASE})
    fetches = []
    monkeypatch.setattr(
        enrichment_router,
        "fetch_url_thumbnail",
        lambda db, sc, url, label: fetches.append((url, label)),
    )
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "r-9", "entity_type": "recording", "apply_cover": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["notes"] == ["No cover art available for this release-group"]
    assert fetches == []


def test_apply_cover_fetch_failure_returns_a_note(client, admin, score, monkeypatch):
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_LOOKUP})

    def boom(db, sc, url, label):
        raise HTTPException(status_code=422, detail="Cannot fetch thumbnail URL: boom")

    monkeypatch.setattr(enrichment_router, "fetch_url_thumbnail", boom)
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "r-1", "entity_type": "recording", "apply_cover": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["notes"] == ["Cover not applied: Cannot fetch thumbnail URL: boom"]


def test_apply_cover_overwrite_requires_confirmation(client, admin, score, monkeypatch):
    _set_custom_thumbnail(client, admin["headers"], score["id"])
    _mock_mb(monkeypatch, {"recording/r-1": REC_LOOKUP, "release-group/rg-1": RG_LOOKUP})
    fetches = []
    monkeypatch.setattr(
        enrichment_router,
        "fetch_url_thumbnail",
        lambda db, sc, url, label: fetches.append((url, label)),
    )
    # A custom thumbnail exists: overwriting it needs the explicit confirmation.
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={"mbid": "r-1", "entity_type": "recording", "apply_cover": True},
        headers=admin["headers"],
    )
    assert r.status_code == 409, r.text
    assert "cover" in r.json()["detail"]
    assert fetches == []  # no side effect before the confirmation
    r = client.post(
        f"/scores/{score['id']}/enrichment/apply",
        json={
            "mbid": "r-1",
            "entity_type": "recording",
            "apply_cover": True,
            "confirm_overwrite": True,
        },
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert fetches == [(COVER_URL, "coverartarchive:rg-1")]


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
    assert r.json()["score"]["composer"] == "Ludwig van Beethoven"
    # 1 search + 1 entity lookup; the second preview and the apply are cached.
    assert len(http_calls) == 2
