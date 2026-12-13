"""Parametrized permission matrix on the M7 global user levels: level x endpoint
(guest = read-only, standard = create/upload/edit, admin = everything + admin API)."""

import uuid

import pytest
from conftest import PDF_BYTES

LEVELS = ["guest", "standard", "admin"]


@pytest.fixture
def setup(client, admin, make_user, set_level, library):
    """A library owned (created) by admin, one user per level, plus an upload by admin."""
    members = {}
    for level in LEVELS:
        user = set_level(make_user(f"{level}-{uuid.uuid4()}@example.com"), level)
        members[level] = user
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("etude.pdf", PDF_BYTES, "application/octet-stream")},
        headers=admin["headers"],
    )
    assert r.status_code == 201
    score = r.json()
    return {"library": library, "members": members, "score": score}


def _upload(client, headers, library_id):
    return client.post(
        f"/libraries/{library_id}/scores/upload",
        files={
            "file": ("new.pdf", PDF_BYTES + uuid.uuid4().hex.encode(), "application/octet-stream")
        },
        headers=headers,
    )


# (action, allowed levels) — admin always allowed via its level
CASES = [
    ("create_library", {"standard", "admin"}),
    ("upload", {"standard", "admin"}),
    ("patch_score", {"standard", "admin"}),
    ("delete_score", {"standard", "admin"}),
    ("patch_library", {"standard", "admin"}),
    ("delete_library", {"standard", "admin"}),
    ("set_cover", {"standard", "admin"}),
    ("add_audio_track", {"standard", "admin"}),
    ("retry_score", {"standard", "admin"}),
    ("rescan_library", {"standard", "admin"}),
    ("read_libraries", {"guest", "standard", "admin"}),
    ("read_library", {"guest", "standard", "admin"}),
    ("read_scores", {"guest", "standard", "admin"}),
    ("read_score", {"guest", "standard", "admin"}),
    ("download_file", {"guest", "standard", "admin"}),
    ("playback_settings", {"guest", "standard", "admin"}),
    ("admin_api", {"admin"}),
]


def _do(client, action, library, score, headers, admin_headers):
    lib_id = library["id"]
    score_id = score["id"]
    if action == "create_library":
        return client.post("/libraries", json={"name": f"L-{uuid.uuid4()}"}, headers=headers)
    if action == "upload":
        return _upload(client, headers, lib_id)
    if action == "patch_score":
        return client.patch(f"/scores/{score_id}", json={"title": "x"}, headers=headers)
    if action == "delete_score":
        return client.delete(f"/scores/{score_id}", headers=headers)
    if action == "patch_library":
        return client.patch(f"/libraries/{lib_id}", json={"description": "x"}, headers=headers)
    if action == "delete_library":
        return client.delete(f"/libraries/{lib_id}", headers=headers)
    if action == "set_cover":
        from test_conversion import PNG_1PX

        return client.put(
            f"/libraries/{lib_id}/cover",
            files={"file": ("c.png", PNG_1PX, "image/png")},
            headers=headers,
        )
    if action == "add_audio_track":
        from conftest import MP3_BYTES

        return client.post(
            f"/scores/{score_id}/audio-tracks",
            files={"file": ("t.mp3", MP3_BYTES, "audio/mpeg")},
            headers=headers,
        )
    if action == "retry_score":
        return client.post(f"/scores/{score_id}/retry", headers=headers)
    if action == "rescan_library":
        return client.post(f"/libraries/{lib_id}/rescan", headers=headers)
    if action == "read_libraries":
        return client.get("/libraries", headers=headers)
    if action == "read_library":
        return client.get(f"/libraries/{lib_id}", headers=headers)
    if action == "read_scores":
        return client.get(f"/libraries/{lib_id}/scores", headers=headers)
    if action == "read_score":
        return client.get(f"/scores/{score_id}", headers=headers)
    if action == "download_file":
        file_id = score["source_files"][0]["id"]
        return client.get(f"/scores/{score_id}/files/{file_id}/download", headers=headers)
    if action == "playback_settings":
        r = client.get(f"/scores/{score_id}/playback-settings", headers=headers)
        if r.status_code == 200:
            return client.put(
                f"/scores/{score_id}/playback-settings",
                json={"tracks": {}, "tempo": 1.0, "zoom": 1.0},
                headers=headers,
            )
        return r
    if action == "admin_api":
        return client.get("/admin/users", headers=headers)
    raise AssertionError(action)  # pragma: no cover


@pytest.mark.parametrize("action,allowed", CASES)
@pytest.mark.parametrize("level", LEVELS)
def test_level_matrix(client, setup, action, allowed, level):
    library = setup["library"]
    score = setup["score"]
    user = setup["members"][level]
    r = _do(client, action, library, score, user["headers"], None)
    if level in allowed:
        # allowed at the permission level (business rules may still answer 4xx, e.g. 409)
        assert r.status_code != 403, f"{level} should be allowed {action}: {r.status_code} {r.text}"
    else:
        assert r.status_code == 403, f"{level} should be forbidden {action}: {r.status_code}"


def test_unauthenticated_requests_rejected(client, setup):
    library = setup["library"]
    score = setup["score"]
    assert client.get("/libraries").status_code == 401
    assert client.get(f"/libraries/{library['id']}").status_code == 401
    assert client.get(f"/libraries/{library['id']}/scores").status_code == 401
    assert client.get(f"/scores/{score['id']}").status_code == 401
    assert client.get("/admin/users").status_code == 401
    assert (
        client.post(
            f"/libraries/{library['id']}/scores/upload",
            files={"file": ("a.pdf", PDF_BYTES, "application/octet-stream")},
        ).status_code
        == 401
    )
