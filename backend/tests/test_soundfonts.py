"""M3 extension: soundfonts directory (SOUNDFONTS_DIR), per-name serving with
traversal protection, and per-user preferences (PATCH /auth/me)."""

import pytest


@pytest.fixture
def soundfonts_dir(tmp_path, monkeypatch):
    """A configured soundfonts directory with two soundfonts and one non-soundfont."""
    from lemoncello.config import settings

    monkeypatch.setattr(settings, "soundfont_path", None)
    d = tmp_path / "soundfonts"
    d.mkdir()
    (d / "b.sf3").write_bytes(b"SF3-bytes")
    (d / "a.sf2").write_bytes(b"SF2-bytes")
    (d / "notes.txt").write_text("not a soundfont")
    (d / "subdir.sf2").mkdir()  # a directory with a soundfont suffix: ignored
    monkeypatch.setattr(settings, "soundfonts_dir", str(d))
    return d


@pytest.fixture
def nothing_configured(monkeypatch):
    from lemoncello.config import settings

    monkeypatch.setattr(settings, "soundfont_path", None)
    monkeypatch.setattr(settings, "soundfonts_dir", None)


# --- listing ---


def test_soundfonts_list_requires_auth(client):
    assert client.get("/soundfonts").status_code == 401
    assert client.get("/soundfonts/a.sf2").status_code == 401


def test_soundfonts_list_empty_when_nothing_configured(client, admin, nothing_configured):
    r = client.get("/soundfonts", headers=admin["headers"])
    assert r.status_code == 200
    assert r.json() == []


def test_soundfonts_list_detects_sf2_sf3_sorted_with_default(client, admin, soundfonts_dir):
    r = client.get("/soundfonts", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert [s["name"] for s in body] == ["a.sf2", "b.sf3"]
    assert body[0]["is_default"] is True
    assert body[1]["is_default"] is False
    assert body[0]["size_bytes"] == len(b"SF2-bytes")


def test_soundfonts_list_single_file_mode(client, admin, monkeypatch, tmp_path):
    from lemoncello.config import settings

    sf = tmp_path / "only.sf2"
    sf.write_bytes(b"x")
    monkeypatch.setattr(settings, "soundfont_path", str(sf))
    monkeypatch.setattr(settings, "soundfonts_dir", None)
    r = client.get("/soundfonts", headers=admin["headers"])
    assert r.status_code == 200
    assert r.json() == [{"name": "only.sf2", "size_bytes": 1, "is_default": True}]


# --- serving ---


def test_default_soundfont_served_from_dir(client, admin, soundfonts_dir):
    r = client.get("/soundfont", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert r.content == b"SF2-bytes"  # first sorted file


def test_soundfont_404_when_nothing_configured(client, admin, nothing_configured):
    r = client.get("/soundfont", headers=admin["headers"])
    assert r.status_code == 404
    assert "SOUNDFONTS_DIR" in r.json()["detail"]


def test_get_soundfont_by_name(client, admin, soundfonts_dir):
    r = client.get("/soundfonts/b.sf3", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert r.content == b"SF3-bytes"


def test_get_soundfont_unknown_name_404(client, admin, soundfonts_dir):
    assert client.get("/soundfonts/nope.sf2", headers=admin["headers"]).status_code == 404


def test_get_soundfont_traversal_is_404(client, admin, soundfonts_dir, tmp_path):
    # A soundfont outside the configured directory must never be served.
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.sf2").write_bytes(b"secret")
    r = client.get("/soundfonts/..%2Foutside%2Fsecret.sf2", headers=admin["headers"])
    assert r.status_code == 404
    assert r.content != b"secret"


# --- per-user preferences (soundfont selection) ---


def test_patch_me_merges_preferences(client, admin):
    r = client.patch(
        "/auth/me",
        json={"preferences": {"soundfont": "a.sf2"}},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["preferences"]["soundfont"] == "a.sf2"
    # A second PATCH merges, it does not replace the whole dict.
    r = client.patch(
        "/auth/me",
        json={"preferences": {"view": "list"}},
        headers=admin["headers"],
    )
    assert r.status_code == 200
    prefs = r.json()["preferences"]
    assert prefs["soundfont"] == "a.sf2"
    assert prefs["view"] == "list"
    me = client.get("/auth/me", headers=admin["headers"]).json()
    assert me["preferences"]["soundfont"] == "a.sf2"


def test_patch_me_requires_auth(client):
    assert client.patch("/auth/me", json={"preferences": {}}).status_code == 401


def test_preferences_are_per_user(client, admin, make_user):
    client.patch("/auth/me", json={"preferences": {"soundfont": "a.sf2"}}, headers=admin["headers"])
    other = make_user()
    me = client.get("/auth/me", headers=other["headers"]).json()
    assert "soundfont" not in (me["preferences"] or {})
