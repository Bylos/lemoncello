"""Libraries CRUD, roles, visibility."""

import uuid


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
