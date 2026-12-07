"""Libraries CRUD, roles, visibility, cover images."""

import uuid

from test_conversion import PNG_1PX


def test_create_library_creator_is_owner(client, admin):
    r = client.post("/libraries", json={"name": "Piano"}, headers=admin["headers"])
    assert r.status_code == 201
    body = r.json()
    assert body["role"] == "owner"
    assert body["score_count"] == 0


def test_duplicate_library_name_rejected(client, admin):
    client.post("/libraries", json={"name": "Piano"}, headers=admin["headers"])
    r = client.post("/libraries", json={"name": "Piano"}, headers=admin["headers"])
    assert r.status_code == 409


def test_user_sees_only_own_libraries(client, admin, make_user, library):
    other = make_user("other@example.com")
    r = client.get("/libraries", headers=other["headers"])
    assert r.status_code == 200
    assert r.json() == []

    r = client.get("/libraries", headers=admin["headers"])
    assert [lib["id"] for lib in r.json()] == [library["id"]]


def test_get_update_delete_library(client, admin, make_user, library):
    other = make_user("other@example.com")
    # non-member cannot even read
    assert client.get(f"/libraries/{library['id']}", headers=other["headers"]).status_code == 403
    # member (guest) can read but not update/delete
    client.put(
        f"/libraries/{library['id']}/members/{other['id']}",
        json={"role": "guest"},
        headers=admin["headers"],
    )
    assert (
        client.patch(
            f"/libraries/{library['id']}", json={"name": "New"}, headers=other["headers"]
        ).status_code
        == 403
    )
    assert client.delete(f"/libraries/{library['id']}", headers=other["headers"]).status_code == 403
    # owner can update and delete
    r = client.patch(
        f"/libraries/{library['id']}",
        json={"name": "Piano renamed", "description": "d"},
        headers=admin["headers"],
    )
    assert r.status_code == 200
    assert r.json()["name"] == "Piano renamed"
    r = client.delete(f"/libraries/{library['id']}", headers=admin["headers"])
    assert r.status_code == 204
    assert client.get(f"/libraries/{library['id']}", headers=admin["headers"]).status_code == 404


def test_list_members(client, admin, make_user, library):
    member = make_user("member@example.com")
    r = client.put(
        f"/libraries/{library['id']}/members/{member['id']}",
        json={"role": "manager"},
        headers=admin["headers"],
    )
    assert r.status_code == 200
    assert r.json()["role"] == "manager"

    r = client.get(f"/libraries/{library['id']}/members", headers=admin["headers"])
    assert r.status_code == 200
    roles = {m["email"]: m["role"] for m in r.json()}
    assert roles == {"admin@example.com": "owner", "member@example.com": "manager"}

    # non-owner cannot manage members
    r = client.put(
        f"/libraries/{library['id']}/members/{admin['id']}",
        json={"role": "guest"},
        headers=member["headers"],
    )
    assert r.status_code == 403


def test_last_owner_cannot_be_removed(client, admin, make_user, library):
    other = make_user("other@example.com")
    client.put(
        f"/libraries/{library['id']}/members/{other['id']}",
        json={"role": "owner"},
        headers=admin["headers"],
    )
    # admin and other are both owners: removing admin is allowed (one owner remains)
    r = client.delete(f"/libraries/{library['id']}/members/{admin['id']}", headers=other["headers"])
    assert r.status_code == 204
    # other is now the last owner: cannot remove himself
    r = client.delete(f"/libraries/{library['id']}/members/{other['id']}", headers=other["headers"])
    assert r.status_code == 409


def test_admin_sees_all_libraries(client, admin, make_user, library):
    # a second user creates their own library; the server admin sees both
    other = make_user("other@example.com")
    client.post("/libraries", json={"name": f"Other-{uuid.uuid4()}"}, headers=other["headers"])
    r = client.get("/libraries", headers=admin["headers"])
    assert r.status_code == 200
    assert len(r.json()) == 2
    # the non-admin user still sees only their own
    r = client.get("/libraries", headers=other["headers"])
    assert len(r.json()) == 1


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


def test_cover_permissions(client, admin, make_user, library):
    lib_id = library["id"]
    client.put(
        f"/libraries/{lib_id}/cover",
        files={"file": ("cover.png", PNG_1PX, "image/png")},
        headers=admin["headers"],
    )
    other = make_user("other@example.com")
    # non-member: no read, no upload
    assert client.get(f"/libraries/{lib_id}/cover", headers=other["headers"]).status_code == 403
    assert (
        client.put(
            f"/libraries/{lib_id}/cover",
            files={"file": ("c.png", PNG_1PX, "image/png")},
            headers=other["headers"],
        ).status_code
        == 403
    )
    # guest member can read the cover but not replace it; manager neither
    client.put(
        f"/libraries/{lib_id}/members/{other['id']}",
        json={"role": "guest"},
        headers=admin["headers"],
    )
    assert client.get(f"/libraries/{lib_id}/cover", headers=other["headers"]).status_code == 200
    assert (
        client.put(
            f"/libraries/{lib_id}/cover",
            files={"file": ("c.png", PNG_1PX, "image/png")},
            headers=other["headers"],
        ).status_code
        == 403
    )
    manager = make_user("manager@example.com")
    client.put(
        f"/libraries/{lib_id}/members/{manager['id']}",
        json={"role": "manager"},
        headers=admin["headers"],
    )
    assert (
        client.put(
            f"/libraries/{lib_id}/cover",
            files={"file": ("c.png", PNG_1PX, "image/png")},
            headers=manager["headers"],
        ).status_code
        == 403
    )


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
