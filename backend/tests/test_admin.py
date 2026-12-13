"""M7: admin API (user management + library x user visibility matrix) and profile."""

import uuid

import pytest
from conftest import PASSWORD, PDF_BYTES


@pytest.fixture
def uploaded_pdf(client, admin, library):
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("etude.pdf", PDF_BYTES, "application/octet-stream")},
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()


# --- admin API access ---


@pytest.mark.parametrize("level", ["guest", "standard"])
def test_admin_api_forbidden_for_non_admin(client, admin, make_user, set_level, level):
    user = set_level(make_user(), level)
    h = user["headers"]
    assert client.get("/admin/users", headers=h).status_code == 403
    assert (
        client.post(
            "/admin/users",
            json={"email": "x@example.com", "password": PASSWORD, "display_name": "X"},
            headers=h,
        ).status_code
        == 403
    )
    assert (
        client.patch(f"/admin/users/{user['id']}", json={"level": "admin"}, headers=h).status_code
        == 403
    )
    assert client.delete(f"/admin/users/{user['id']}", headers=h).status_code == 403
    assert client.get("/admin/libraries", headers=h).status_code == 403


def test_admin_api_requires_auth(client):
    assert client.get("/admin/users").status_code == 401


# --- user management ---


def test_list_users(client, admin, make_user):
    make_user("a@example.com")
    r = client.get("/admin/users", headers=admin["headers"])
    assert r.status_code == 200
    users = {u["email"]: u for u in r.json()}
    assert users["admin@example.com"]["level"] == "admin"
    assert users["admin@example.com"]["has_password"] is True
    assert users["a@example.com"]["level"] == "guest"  # new users default to guest (M7)


def test_create_local_user_at_any_level(client, admin):
    r = client.post(
        "/admin/users",
        json={
            "email": "made@example.com",
            "password": PASSWORD,
            "display_name": "Made",
            "level": "standard",
        },
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    assert r.json()["level"] == "standard"
    assert r.json()["has_password"] is True
    # the created user can log in
    r = client.post("/auth/login", json={"email": "made@example.com", "password": PASSWORD})
    assert r.status_code == 200
    # duplicate email rejected
    r = client.post(
        "/admin/users",
        json={"email": "made@example.com", "password": PASSWORD, "display_name": "Dup"},
        headers=admin["headers"],
    )
    assert r.status_code == 409


def test_promote_and_demote(client, admin, make_user, set_level):
    user = make_user()
    assert user["level"] == "guest"
    r = client.patch(
        f"/admin/users/{user['id']}", json={"level": "standard"}, headers=admin["headers"]
    )
    assert r.status_code == 200 and r.json()["level"] == "standard"
    # promote to admin, then demote back
    r = client.patch(
        f"/admin/users/{user['id']}", json={"level": "admin"}, headers=admin["headers"]
    )
    assert r.status_code == 200 and r.json()["level"] == "admin"
    r = client.patch(
        f"/admin/users/{user['id']}", json={"level": "guest"}, headers=admin["headers"]
    )
    assert r.status_code == 200 and r.json()["level"] == "guest"
    # unknown user
    r = client.patch(
        f"/admin/users/{uuid.uuid4()}", json={"level": "admin"}, headers=admin["headers"]
    )
    assert r.status_code == 404


def test_cannot_demote_last_admin(client, admin, make_user):
    # admin is the only admin: demoting themselves must fail
    r = client.patch(
        f"/admin/users/{admin['id']}", json={"level": "standard"}, headers=admin["headers"]
    )
    assert r.status_code == 409
    # with a second admin, self-demotion is fine
    other = make_user("second-admin@example.com")
    client.patch(f"/admin/users/{other['id']}", json={"level": "admin"}, headers=admin["headers"])
    r = client.patch(
        f"/admin/users/{admin['id']}", json={"level": "standard"}, headers=admin["headers"]
    )
    assert r.status_code == 200


def test_delete_user_cascades_grants_and_playback_settings(
    client, admin, make_user, library, uploaded_pdf
):
    from sqlalchemy import func, select

    from lemoncello.db import SessionLocal
    from lemoncello.models import LibraryUserGrant, PlaybackSetting

    user = make_user()
    # give the user a visibility grant (via the API) and a playback settings row
    r = client.put(
        f"/admin/libraries/{library['id']}/grants/{user['id']}", headers=admin["headers"]
    )
    assert r.status_code == 200
    db = SessionLocal()
    try:
        db.add(
            PlaybackSetting(
                score_id=uuid.UUID(uploaded_pdf["id"]),
                user_id=uuid.UUID(user["id"]),
                settings={"tempo": 1.5},
            )
        )
        db.commit()
    finally:
        db.close()

    r = client.delete(f"/admin/users/{user['id']}", headers=admin["headers"])
    assert r.status_code == 204
    remaining = client.get("/admin/users", headers=admin["headers"]).json()
    assert all(u["id"] != user["id"] for u in remaining)

    db = SessionLocal()
    try:
        assert (
            db.execute(
                select(func.count())
                .select_from(LibraryUserGrant)
                .where(LibraryUserGrant.user_id == uuid.UUID(user["id"]))
            ).scalar_one()
            == 0
        )
        assert (
            db.execute(
                select(func.count())
                .select_from(PlaybackSetting)
                .where(PlaybackSetting.user_id == uuid.UUID(user["id"]))
            ).scalar_one()
            == 0
        )
    finally:
        db.close()
    # deleting again: 404
    assert client.delete(f"/admin/users/{user['id']}", headers=admin["headers"]).status_code == 404


def test_cannot_delete_own_account(client, admin):
    r = client.delete(f"/admin/users/{admin['id']}", headers=admin["headers"])
    assert r.status_code == 409


# --- library x user visibility matrix ---


def test_visibility_matrix_and_access(client, admin, make_user, library):
    user = make_user("member@example.com")

    # default: unrestricted -> visible to all
    r = client.get("/admin/libraries", headers=admin["headers"])
    assert r.status_code == 200
    row = next(v for v in r.json() if v["library_id"] == library["id"])
    assert row["is_restricted"] is False and row["grants"] == []
    assert library["id"] in [
        lib["id"] for lib in client.get("/libraries", headers=user["headers"]).json()
    ]

    # restrict the library: the user loses visibility and score access
    r = client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200 and r.json()["is_restricted"] is True
    assert client.get("/libraries", headers=user["headers"]).json() == []
    assert client.get(f"/libraries/{library['id']}", headers=user["headers"]).status_code == 403
    assert (
        client.get(f"/libraries/{library['id']}/scores", headers=user["headers"]).status_code == 403
    )
    # admin still sees it
    assert len(client.get("/libraries", headers=admin["headers"]).json()) == 1

    # grant the user: visibility restored
    r = client.put(
        f"/admin/libraries/{library['id']}/grants/{user['id']}", headers=admin["headers"]
    )
    assert r.status_code == 200
    grant_ids = [g["user_id"] for g in r.json()["grants"]]
    assert user["id"] in grant_ids
    assert len(client.get("/libraries", headers=user["headers"]).json()) == 1
    assert client.get(f"/libraries/{library['id']}", headers=user["headers"]).status_code == 200

    # removing the grant hides it again; idempotent re-add, 404s on unknown ids
    r = client.delete(
        f"/admin/libraries/{library['id']}/grants/{user['id']}", headers=admin["headers"]
    )
    assert r.status_code == 200 and r.json()["grants"] == []
    assert client.get("/libraries", headers=user["headers"]).json() == []
    assert (
        client.delete(
            f"/admin/libraries/{library['id']}/grants/{user['id']}", headers=admin["headers"]
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/admin/libraries/{uuid.uuid4()}/grants/{user['id']}", headers=admin["headers"]
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/admin/libraries/{library['id']}/grants/{uuid.uuid4()}", headers=admin["headers"]
        ).status_code
        == 404
    )


def test_restricted_library_hidden_from_global_scores_listing(client, admin, make_user, library):
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("a.pdf", PDF_BYTES, "application/octet-stream")},
        headers=admin["headers"],
    )
    assert r.status_code == 201
    user = make_user()
    assert client.get("/scores", headers=user["headers"]).json()["total"] == 1
    client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    assert client.get("/scores", headers=user["headers"]).json()["total"] == 0
    assert client.get("/scores", headers=admin["headers"]).json()["total"] == 1


# --- profile (all users) ---


def test_profile_update_display_name_and_preferences(client, admin, make_user):
    user = make_user()  # not the first account: guest level
    r = client.patch(
        "/auth/me",
        json={"display_name": "New Name", "preferences": {"soundfont": "x.sf2"}},
        headers=user["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["display_name"] == "New Name"
    assert body["preferences"]["soundfont"] == "x.sf2"
    assert body["level"] == "guest"
    # persisted + merged (not replaced)
    client.patch("/auth/me", json={"preferences": {"theme": "dark"}}, headers=user["headers"])
    me = client.get("/auth/me", headers=user["headers"]).json()
    assert me["display_name"] == "New Name"
    assert me["preferences"] == {"soundfont": "x.sf2", "theme": "dark"}


def test_profile_rejects_empty_display_name(client, admin, make_user):
    user = make_user()
    r = client.patch("/auth/me", json={"display_name": ""}, headers=user["headers"])
    assert r.status_code == 422
