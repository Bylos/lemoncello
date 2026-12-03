"""Parametrized permission matrix: role x endpoint (roadmap risk mitigation)."""

import uuid

import pytest
from conftest import PDF_BYTES

ROLES = ["guest", "manager", "owner"]


@pytest.fixture
def setup(client, admin, make_user, library):
    """A library owned by admin, one member per role, plus one user with no role."""
    members = {}
    for role in ROLES:
        user = make_user(f"{role}-{uuid.uuid4()}@example.com")
        r = client.put(
            f"/libraries/{library['id']}/members/{user['id']}",
            json={"role": role},
            headers=admin["headers"],
        )
        assert r.status_code == 200
        members[role] = user
    outsider = make_user("outsider@example.com")
    # one score uploaded by admin to act upon
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("etude.pdf", PDF_BYTES, "application/octet-stream")},
        headers=admin["headers"],
    )
    assert r.status_code == 201
    score = r.json()
    return {"library": library, "members": members, "outsider": outsider, "score": score}


def _upload(client, headers, library_id):
    return client.post(
        f"/libraries/{library_id}/scores/upload",
        files={
            "file": ("new.pdf", PDF_BYTES + uuid.uuid4().hex.encode(), "application/octet-stream")
        },
        headers=headers,
    )


# (action, allowed roles) — admin always allowed, outsider never
CASES = [
    ("upload", {"manager", "owner"}),
    ("patch_score", {"manager", "owner"}),
    ("delete_score", {"manager", "owner"}),
    ("patch_library", {"owner"}),
    ("set_member_role", {"owner"}),
    ("read_scores", {"guest", "manager", "owner"}),
    ("read_library", {"guest", "manager", "owner"}),
]


@pytest.mark.parametrize("action,allowed", CASES)
@pytest.mark.parametrize("role", ROLES + ["outsider"])
def test_role_matrix(client, admin, setup, action, allowed, role):
    library = setup["library"]
    score = setup["score"]
    user = setup["outsider"] if role == "outsider" else setup["members"][role]
    h = user["headers"]

    if action == "upload":
        r = _upload(client, h, library["id"])
    elif action == "patch_score":
        r = client.patch(f"/scores/{score['id']}", json={"title": "x"}, headers=h)
    elif action == "delete_score":
        r = client.delete(f"/scores/{score['id']}", headers=h)
    elif action == "patch_library":
        r = client.patch(f"/libraries/{library['id']}", json={"description": "x"}, headers=h)
    elif action == "set_member_role":
        r = client.put(
            f"/libraries/{library['id']}/members/{setup['members']['guest']['id']}",
            json={"role": "manager"},
            headers=h,
        )
    elif action == "read_scores":
        r = client.get(f"/libraries/{library['id']}/scores", headers=h)
    elif action == "read_library":
        r = client.get(f"/libraries/{library['id']}", headers=h)
    else:  # pragma: no cover
        raise AssertionError(action)

    if role in allowed:
        assert r.status_code < 400, f"{role} should be allowed {action}: {r.status_code} {r.text}"
    else:
        assert r.status_code == 403, f"{role} should be forbidden {action}: {r.status_code}"


@pytest.mark.parametrize("action,allowed", CASES)
def test_admin_bypasses_roles(client, admin, setup, action, allowed):
    library = setup["library"]
    score = setup["score"]
    h = admin["headers"]
    if action == "upload":
        r = _upload(client, h, library["id"])
    elif action == "patch_score":
        r = client.patch(f"/scores/{score['id']}", json={"title": "admin edit"}, headers=h)
    elif action == "delete_score":
        r = client.delete(f"/scores/{score['id']}", headers=h)
    elif action == "patch_library":
        r = client.patch(f"/libraries/{library['id']}", json={"description": "admin"}, headers=h)
    elif action == "set_member_role":
        r = client.put(
            f"/libraries/{library['id']}/members/{setup['members']['guest']['id']}",
            json={"role": "owner"},
            headers=h,
        )
    elif action == "read_scores":
        r = client.get(f"/libraries/{library['id']}/scores", headers=h)
    else:
        r = client.get(f"/libraries/{library['id']}", headers=h)
    assert r.status_code < 400


def test_unauthenticated_requests_rejected(client, setup):
    library = setup["library"]
    score = setup["score"]
    assert client.get("/libraries").status_code == 401
    assert client.get(f"/libraries/{library['id']}").status_code == 401
    assert client.get(f"/libraries/{library['id']}/scores").status_code == 401
    assert client.get(f"/scores/{score['id']}").status_code == 401
    assert (
        client.post(
            f"/libraries/{library['id']}/scores/upload",
            files={"file": ("a.pdf", PDF_BYTES, "application/octet-stream")},
        ).status_code
        == 401
    )
