"""Libraries CRUD, M7 default visibility (every user sees unrestricted libraries),
cover images, and level-based write permissions."""

import uuid

from test_conversion import PNG_1PX


def test_create_library_standard_and_admin_only(client, admin, make_user, set_level):
    guest = make_user("guest@example.com")
    r = client.post("/libraries", json={"name": "Piano"}, headers=guest["headers"])
    assert r.status_code == 403  # guest: read-only (M7)

    standard = set_level(make_user("standard@example.com"), "standard")
    r = client.post("/libraries", json={"name": "Piano"}, headers=standard["headers"])
    assert r.status_code == 201
    body = r.json()
    assert body["is_restricted"] is False
    assert body["score_count"] == 0
    assert "role" not in body  # the per-library role model is gone (M7)

    r = client.post("/libraries", json={"name": "Orchestra"}, headers=admin["headers"])
    assert r.status_code == 201


def test_duplicate_library_name_rejected(client, admin):
    client.post("/libraries", json={"name": "Piano"}, headers=admin["headers"])
    r = client.post("/libraries", json={"name": "Piano"}, headers=admin["headers"])
    assert r.status_code == 409


def test_every_user_sees_unrestricted_libraries_by_default(client, admin, make_user, library):
    # M7: no grant needed — every library is visible to every user unless restricted.
    other = make_user("other@example.com")
    assert other["level"] == "guest"
    r = client.get("/libraries", headers=other["headers"])
    assert r.status_code == 200
    assert [lib["id"] for lib in r.json()] == [library["id"]]

    r = client.get("/libraries", headers=admin["headers"])
    assert [lib["id"] for lib in r.json()] == [library["id"]]


def test_get_update_delete_library(client, admin, make_user, set_level, library):
    guest = make_user("guest@example.com")
    # guest can read (default visibility) but not update/delete
    assert client.get(f"/libraries/{library['id']}", headers=guest["headers"]).status_code == 200
    assert (
        client.patch(
            f"/libraries/{library['id']}", json={"name": "New"}, headers=guest["headers"]
        ).status_code
        == 403
    )
    assert client.delete(f"/libraries/{library['id']}", headers=guest["headers"]).status_code == 403

    standard = set_level(make_user("standard@example.com"), "standard")
    r = client.patch(
        f"/libraries/{library['id']}",
        json={"name": "Piano renamed", "description": "d"},
        headers=standard["headers"],
    )
    assert r.status_code == 200
    assert r.json()["name"] == "Piano renamed"
    r = client.delete(f"/libraries/{library['id']}", headers=admin["headers"])
    assert r.status_code == 204
    assert client.get(f"/libraries/{library['id']}", headers=admin["headers"]).status_code == 404


def test_admin_sees_all_libraries(client, admin, make_user, set_level, library):
    # a standard user creates their own library; everyone sees both (unrestricted)
    other = set_level(make_user("other@example.com"), "standard")
    client.post("/libraries", json={"name": f"Other-{uuid.uuid4()}"}, headers=other["headers"])
    r = client.get("/libraries", headers=admin["headers"])
    assert r.status_code == 200
    assert len(r.json()) == 2
    r = client.get("/libraries", headers=other["headers"])
    assert len(r.json()) == 2


def test_cover_upload_get_and_flag(client, admin, library):
    lib_id = library["id"]
    # no cover yet
    assert client.get(f"/libraries/{lib_id}/cover", headers=admin["headers"]).status_code == 404
    assert client.get(f"/libraries/{lib_id}", headers=admin["headers"]).json()["has_cover"] is False
    # upload a PNG cover
    r = client.put(
        f"/libraries/{lib_id}/cover",
        files={"file": ("cover.png", PNG_1PX, "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["has_cover"] is True
    # the flag is exposed by the list endpoint too
    listed = client.get("/libraries", headers=admin["headers"]).json()
    assert [lib["has_cover"] for lib in listed if lib["id"] == lib_id] == [True]
    # download returns the exact bytes
    r = client.get(f"/libraries/{lib_id}/cover", headers=admin["headers"])
    assert r.status_code == 200
    assert r.content == PNG_1PX
    # re-uploading replaces the cover (a single cover.* file remains on disk)
    from lemoncello import storage

    r = client.put(
        f"/libraries/{lib_id}/cover",
        files={"file": ("new-cover.png", PNG_1PX, "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 200
    assert len(list(storage.library_dir(library["id"]).glob("cover.*"))) == 1


def test_cover_upload_rejects_non_image(client, admin, library):
    r = client.put(
        f"/libraries/{library['id']}/cover",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
        headers=admin["headers"],
    )
    assert r.status_code == 415


def test_cover_permissions(client, admin, make_user, set_level, library):
    lib_id = library["id"]
    client.put(
        f"/libraries/{lib_id}/cover",
        files={"file": ("cover.png", PNG_1PX, "image/png")},
        headers=admin["headers"],
    )
    guest = make_user("guest@example.com")
    # guest can read the cover (default visibility) but not replace it
    assert client.get(f"/libraries/{lib_id}/cover", headers=guest["headers"]).status_code == 200
    assert (
        client.put(
            f"/libraries/{lib_id}/cover",
            files={"file": ("c.png", PNG_1PX, "image/png")},
            headers=guest["headers"],
        ).status_code
        == 403
    )
    standard = set_level(make_user("standard@example.com"), "standard")
    r = client.put(
        f"/libraries/{lib_id}/cover",
        files={"file": ("c.png", PNG_1PX, "image/png")},
        headers=standard["headers"],
    )
    assert r.status_code == 200


def test_delete_library_removes_cover_file(client, admin, library):
    from lemoncello import storage

    lib_id = library["id"]
    client.put(
        f"/libraries/{lib_id}/cover",
        files={"file": ("cover.png", PNG_1PX, "image/png")},
        headers=admin["headers"],
    )
    cover_files = list(storage.library_dir(library["id"]).glob("cover.*"))
    assert len(cover_files) == 1
    r = client.delete(f"/libraries/{lib_id}", headers=admin["headers"])
    assert r.status_code == 204
    assert not storage.library_dir(library["id"]).exists()
