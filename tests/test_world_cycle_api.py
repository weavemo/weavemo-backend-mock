"""World V2 API authentication and response regression tests."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from main import app
from db.database import get_supabase
from dependencies.auth import get_current_user


def make_payload():
    return {
        "enabled": False,
        "state": "first_egg",
        "entry": "first_egg",
        "has_first_settlement": False,
        "cycle_status": "idle",
        "revision": 0,
        "free_egg_used": False,
        "can_claim_free_egg": False,
        "can_purchase_egg": False,
        "sanctuary_count": 0,
        "resident_bird_count": 0,
        "collected_species_count": 0,
        "active_lifecycle_id": None,
        "companion": None,
        "journey": None,
        "server_now": "2026-12-12T12:00:00+00:00",
    }


class FakeDB:
    def __init__(self):
        self.calls = []
        self.payload = make_payload()
        self.error = None

    def rpc(self, name, params):
        self.calls.append((name, deepcopy(params)))
        return self

    def execute(self):
        if self.error is not None:
            raise self.error

        return SimpleNamespace(
            data=deepcopy(self.payload)
        )

    def table(self, name):
        raise AssertionError(
            f"Unexpected table access: {name}"
        )


@pytest.fixture
def context():
    db = FakeDB()
    identity = {"user_id": 101}
    previous = dict(app.dependency_overrides)

    app.dependency_overrides[get_supabase] = lambda: db
    app.dependency_overrides[get_current_user] = (
        lambda: identity
    )

    try:
        with TestClient(app) as client:
            yield client, db, identity
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_authenticated_state(context):
    client, db, _ = context

    response = client.get("/world/cycle")

    assert response.status_code == 200
    assert response.json()["state"] == "first_egg"
    assert len(response.json()) == 16
    assert db.calls == [
        ("get_world_cycle_v2", {"p_user_id": 101})
    ]


def test_no_store_cache(context):
    client, _, _ = context

    response = client.get("/world/cycle")

    assert response.status_code == 200
    assert response.headers["cache-control"] == (
        "private, no-store"
    )


def test_query_user_id_cannot_override_identity(context):
    client, db, _ = context

    response = client.get(
        "/world/cycle?user_id=999&p_user_id=999"
    )

    assert response.status_code == 200
    assert db.calls == [
        ("get_world_cycle_v2", {"p_user_id": 101})
    ]


def test_body_user_id_cannot_override_identity(context):
    client, db, _ = context

    response = client.request(
        "GET",
        "/world/cycle",
        json={"user_id": 999, "p_user_id": 999},
    )

    assert response.status_code == 200
    assert db.calls == [
        ("get_world_cycle_v2", {"p_user_id": 101})
    ]


def test_distinct_authenticated_users(context):
    client, db, identity = context

    assert client.get("/world/cycle").status_code == 200

    identity["user_id"] = 202

    assert client.get("/world/cycle").status_code == 200

    assert db.calls == [
        ("get_world_cycle_v2", {"p_user_id": 101}),
        ("get_world_cycle_v2", {"p_user_id": 202}),
    ]


def test_missing_authentication(context):
    client, db, _ = context

    app.dependency_overrides.pop(
        get_current_user, None
    )

    response = client.get("/world/cycle")

    assert response.status_code in (401, 403)
    assert db.calls == []


def test_invalid_access_token(context):
    client, db, _ = context

    app.dependency_overrides.pop(
        get_current_user, None
    )

    response = client.get(
        "/world/cycle",
        headers={
            "Authorization": "Bearer invalid-token"
        },
    )

    assert response.status_code == 401
    assert db.calls == []


@pytest.mark.parametrize(
    "invalid_id",
    [None, True, 0, -1, "101", 2**63],
)
def test_invalid_authenticated_user_id(
    context, invalid_id
):
    client, db, identity = context

    identity["user_id"] = invalid_id

    response = client.get("/world/cycle")

    assert response.status_code == 503
    assert db.calls == []


def test_disabled_world_cannot_acquire_egg(context):
    client, _, _ = context

    response = client.get("/world/cycle")
    data = response.json()

    assert response.status_code == 200
    assert data["enabled"] is False
    assert data["can_claim_free_egg"] is False
    assert data["can_purchase_egg"] is False


def test_rpc_failure_is_sanitized(context):
    client, db, _ = context

    db.error = RuntimeError(
        "private-database-error"
    )

    response = client.get("/world/cycle")

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Could not load world cycle"
    }
    assert "private-database-error" not in response.text
    assert response.headers["cache-control"] == (
        "private, no-store"
    )


@pytest.mark.parametrize(
    "invalid_payload",
    [None, [], "invalid", {}],
)
def test_malformed_rpc_response(
    context, invalid_payload
):
    client, db, _ = context

    db.payload = invalid_payload

    response = client.get("/world/cycle")

    assert response.status_code == 503


def test_inconsistent_rpc_response(context):
    client, db, _ = context

    db.payload["entry"] = "hub"

    response = client.get("/world/cycle")

    assert response.status_code == 503


def test_unexpected_rpc_field_is_rejected(context):
    client, db, _ = context

    db.payload["private_internal_field"] = "secret"

    response = client.get("/world/cycle")

    assert response.status_code == 503
    assert "secret" not in response.text


def test_write_methods_not_available(context):
    client, db, _ = context

    for method in ("POST", "PUT", "PATCH", "DELETE"):
        response = client.request(
            method,
            "/world/cycle",
        )

        assert response.status_code == 405

    assert db.calls == []


def test_settled_world_returns_hub(context):
    client, db, _ = context

    db.payload.update({
        "state": "settled",
        "entry": "hub",
        "has_first_settlement": True,
        "free_egg_used": True,
        "sanctuary_count": 1,
        "resident_bird_count": 2,
        "collected_species_count": 1,
    })

    response = client.get("/world/cycle")

    assert response.status_code == 200

    data = response.json()

    assert data["entry"] == "hub"
    assert data["resident_bird_count"] == 2
    assert data["collected_species_count"] == 1
    assert data["active_lifecycle_id"] is None


def test_egg_species_remains_hidden(context):
    client, db, _ = context

    lifecycle = "11111111-1111-4111-8111-111111111111"

    db.payload.update({
        "state": "egg",
        "entry": "egg",
        "cycle_status": "raising",
        "free_egg_used": True,
        "active_lifecycle_id": lifecycle,
        "companion": {
            "lifecycle_id": lifecycle,
            "stage": "egg",
            "species_key": None,
            "growth_phase": 1,
            "energy": None,
            "ready_at": None,
        },
    })

    response = client.get("/world/cycle")

    assert response.status_code == 200
    assert response.json()["companion"]["species_key"] is None

    db.payload["companion"]["species_key"] = "eagle"

    response = client.get("/world/cycle")

    assert response.status_code == 503
