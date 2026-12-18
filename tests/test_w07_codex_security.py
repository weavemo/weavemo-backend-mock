import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from db.database import get_supabase
from dependencies.auth import get_current_user
from routers import admin_operating, world_map
from test_w05_admin_security import MockDB

PROGRESS = "/world/codex"
CLAIM = PROGRESS + "/claim"
CATALOG = "/admin/operating/codex/catalog"
SAVE = "/admin/operating/codex/save"

def claim(**extra):
    return {
        "reward_key": "birds_01",
        "expected_version": 1,
        **extra,
    }

def save(**extra):
    return {
        "key": "birds_01",
        "expected": 1,
        "value": {
            "token_amount": 10,
            "reward_item_ids": [],
            "badge_ids": [],
            "decor_rewards": [],
            "is_enabled": False,
            **extra,
        },
    }

@pytest.fixture
def env():
    db = MockDB()
    app = FastAPI()
    app.include_router(world_map.router, prefix="/world")
    app.include_router(admin_operating.router)
    app.dependency_overrides[get_supabase] = lambda: db
    app.dependency_overrides[get_current_user] = (
        lambda: {"user_id": 101}
    )
    with TestClient(app) as client:
        yield app, client, db

def request(client, path):
    if path == CLAIM:
        return client.post(path, json=claim())
    if path == SAVE:
        return client.post(path, json=save())
    return client.get(path)

@pytest.mark.parametrize("path", [
    PROGRESS, CLAIM, CATALOG, SAVE
])
def test_authentication_required(env, path):
    app, client, db = env

    def deny():
        raise HTTPException(401, "Not authenticated")

    app.dependency_overrides[get_current_user] = deny
    assert request(client, path).status_code == 401
    assert db.calls == []

@pytest.mark.parametrize("path", [CATALOG, SAVE])
def test_nonadmin_denied(env, path):
    app, client, db = env
    db.allowed = False
    assert request(client, path).status_code == 403
    assert db.calls == []

@pytest.mark.parametrize("path,name,identity_key", [
    (PROGRESS, "get_world_codex_progress_v1", "p_user_id"),
    (CLAIM, "claim_world_codex_reward_v1", "p_user_id"),
    (CATALOG, "admin_world_codex_catalog_v1", "p_admin_id"),
    (SAVE, "admin_world_codex_save_v1", "p_admin_id"),
])
def test_rpc_identity(env, path, name, identity_key):
    app, client, db = env
    response = request(client, path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert len(db.calls) == 1
    assert db.calls[0][0] == name
    assert db.calls[0][1][identity_key] == 101

@pytest.mark.parametrize("field", [
    "user_id", "p_user_id", "admin_id", "token_amount"
])
def test_claim_spoof_rejected(env, field):
    app, client, db = env
    response = client.post(
        CLAIM, json=claim(**{field: 999})
    )
    assert response.status_code == 422
    assert db.calls == []

@pytest.mark.parametrize("version", [
    0, -1, True, "1", 1.5, 2147483648
])
def test_invalid_claim_version(env, version):
    app, client, db = env
    response = client.post(
        CLAIM, json=claim(expected_version=version)
    )
    assert response.status_code == 422
    assert db.calls == []

@pytest.mark.parametrize("key", [
    "", "../birds_01", "BIRDS_01", "a" * 129
])
def test_invalid_reward_key(env, key):
    app, client, db = env
    response = client.post(
        CLAIM, json=claim(reward_key=key)
    )
    assert response.status_code == 422
    assert db.calls == []

@pytest.mark.parametrize("amount", [
    -1, True, "10", 1.5, 9007199254740992
])
def test_invalid_token_amount(env, amount):
    app, client, db = env
    response = client.post(
        SAVE, json=save(token_amount=amount)
    )
    assert response.status_code == 422
    assert db.calls == []

def test_activation_blocked(env):
    app, client, db = env
    response = client.post(
        SAVE, json=save(is_enabled=True)
    )
    assert response.status_code == 422
    assert db.calls == []

def test_admin_identity_spoof(env):
    app, client, db = env
    body = save()
    body["p_admin_id"] = 999
    assert client.post(SAVE, json=body).status_code == 422
    assert db.calls == []

@pytest.mark.parametrize("quantity", [0, -1, 100, True, "1"])
def test_invalid_decor_quantity(env, quantity):
    app, client, db = env
    response = client.post(
        SAVE,
        json=save(decor_rewards=[{
            "product_key": "test_decor",
            "quantity": quantity,
        }]),
    )
    assert response.status_code == 422
    assert db.calls == []

@pytest.mark.parametrize("reason", [
    "world_disabled",
    "reward_disabled",
    "requirement_not_met",
    "version_conflict",
    "reward_not_configured",
])
def test_claim_conflict_mapping(env, reason):
    app, client, db = env
    db.reply = {"ok": False, "reason": reason}
    response = client.post(CLAIM, json=claim())
    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == reason

def test_admin_version_conflict(env):
    app, client, db = env
    db.reply = {"ok": False, "reason": "version_conflict"}
    response = client.post(SAVE, json=save())
    assert response.status_code == 409

def test_rpc_admin_denied(env):
    app, client, db = env
    db.reply = {"ok": False, "reason": "admin_required"}
    assert client.get(CATALOG).status_code == 403

@pytest.mark.parametrize("path", [
    PROGRESS, CLAIM, CATALOG, SAVE
])
def test_malformed_rpc_response(env, path):
    app, client, db = env
    db.reply = {"unexpected": True}
    assert request(client, path).status_code == 503

def test_admin_lookup_failure(env):
    app, client, db = env
    db.lookup_error = True
    assert client.get(CATALOG).status_code == 503
    assert db.calls == []

def test_claim_replay_response(env):
    app, client, db = env
    db.reply = {
        "ok": True,
        "claimed": True,
        "replayed": True,
        "tokens_granted": 10,
    }
    response = client.post(CLAIM, json=claim())
    assert response.status_code == 200
    assert response.json()["replayed"] is True

def test_claim_parameters(env):
    app, client, db = env
    assert client.post(
        CLAIM, json=claim(expected_version=3)
    ).status_code == 200
    assert db.calls[0][1] == {
        "p_user_id": 101,
        "p_reward_key": "birds_01",
        "p_expected_version": 3,
    }

def test_admin_save_parameters(env):
    app, client, db = env
    body = save()
    assert client.post(SAVE, json=body).status_code == 200
    assert db.calls[0][1] == {
        "p_admin_id": 101,
        "p_reward_key": "birds_01",
        "p_expected_version": 1,
        "p_value": body["value"],
    }


# W07-07C strict reward validation
@pytest.mark.parametrize("value", [
    True, "1", 0, -1, 1.5, 9007199254740992
])
def test_strict_badge_id(env, value):
    app, client, db = env
    response = client.post(
        SAVE, json=save(badge_ids=[value])
    )
    assert response.status_code == 422
    assert db.calls == []

@pytest.mark.parametrize("value", [
    "invalid-uuid", 123
])
def test_invalid_reward_uuid(env, value):
    app, client, db = env
    response = client.post(
        SAVE, json=save(reward_item_ids=[value])
    )
    assert response.status_code == 422
    assert db.calls == []

@pytest.mark.parametrize("value", [
    {"badge_ids": [1, 1]},
    {"reward_item_ids": [
        "abcdef00-0000-0000-0000-000000000001",
        "ABCDEF00-0000-0000-0000-000000000001"
    ]},
    {"decor_rewards": [
        {"product_key": "test", "quantity": 1},
        {"product_key": "test", "quantity": 2}
    ]},
    {"is_enabled": 0}
])
def test_invalid_reward_configuration(env, value):
    app, client, db = env
    response = client.post(SAVE, json=save(**value))
    assert response.status_code == 422
    assert db.calls == []


# W07-07E production route regression
@pytest.mark.parametrize("path,method", [
    (PROGRESS, "get"),
    (CLAIM, "post"),
    (CATALOG, "get"),
    (SAVE, "post"),
])
def test_production_codex_route(path, method):
    from main import app
    paths = app.openapi()["paths"]
    assert path in paths
    assert method in paths[path]

def test_obsolete_codex_route_absent():
    from main import app
    paths = app.openapi()["paths"]
    assert "/world/v2/codex" not in paths
    assert "/world/v2/codex/claim" not in paths
