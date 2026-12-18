from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from db.database import get_supabase
from dependencies.auth import get_current_user
from routers import admin_operating as admin


class MockDB:
    def __init__(self):
        self.allowed = True
        self.lookup_error = False
        self.calls = []
        self.lookup_ids = []
        self.reply = {"ok": True}

    def table(self, name):
        assert name == "app_admins"
        return self

    def select(self, *args):
        return self

    def eq(self, key, value):
        assert key == "user_id"
        self.lookup_ids.append(value)
        return self

    def limit(self, *args):
        return self

    def execute(self):
        if self.lookup_error:
            raise RuntimeError("lookup failed")
        return SimpleNamespace(
            data=[{"user_id": 101}] if self.allowed else []
        )

    def rpc(self, name, params):
        self.calls.append((name, params))
        return SimpleNamespace(
            execute=lambda: SimpleNamespace(data=self.reply)
        )


@pytest.fixture
def env():
    db = MockDB()
    app = FastAPI()
    app.include_router(admin.router)
    app.dependency_overrides[get_supabase] = lambda: db
    app.dependency_overrides[get_current_user] = (
        lambda: {"user_id": 101}
    )
    with TestClient(app) as client:
        yield app, client, db


BASE = "/admin/operating"

READS = [
    "/egg", "/exchange", "/xp", "/growth",
    "/difficulty", "/journey", "/mystery", "/audit",
    "/shop/catalog", "/collection/catalog",
    "/premium/catalog", "/system/catalog",
]

WRITES = [
    ("/" + section, {"expected": {}, "value": {}})
    for section in [
        "egg", "exchange", "xp", "growth",
        "difficulty", "journey", "mystery"
    ]
] + [
    ("/shop/save", {
        "kind": "draft", "expected": 1, "value": {}
    }),
    ("/shop/register", {
        "key": "test_item", "expected": 1
    }),
    ("/shop/care", {
        "key": "test_item", "expected": 1,
        "price": 10, "enabled": False
    }),
    ("/shop/links", {
        "key": "test_item", "expected": [], "stores": []
    }),
    ("/shop/activation", {
        "key": "test_item", "expected": 1, "enabled": True
    }),
    ("/collection/save", {
        "expected": 1, "value": {}
    }),
    ("/premium/save", {
        "feature_key": "community_post",
        "expected": 1, "premium_required": True
    }),
    ("/system/save", {
        "expected": "2026-01-01T00:00:00+00:00",
        "enabled": True
    }),
]


@pytest.mark.parametrize("path", READS)
def test_non_admin_read_denied(env, path):
    app, client, db = env
    db.allowed = False
    assert client.get(BASE + path).status_code == 403
    assert db.calls == []


@pytest.mark.parametrize("path,body", WRITES)
def test_non_admin_write_denied(env, path, body):
    app, client, db = env
    db.allowed = False
    assert client.post(BASE + path, json=body).status_code == 403
    assert db.calls == []


@pytest.mark.parametrize("path", READS)
def test_admin_read_allowed(env, path):
    app, client, db = env
    response = client.get(BASE + path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert len(db.calls) == 1
    assert db.calls[0][1]["p_admin_id"] == 101
    assert db.lookup_ids == [101]


def test_unauthenticated_denied(env):
    app, client, db = env

    def deny():
        raise HTTPException(401, "Not authenticated")

    app.dependency_overrides[get_current_user] = deny
    assert client.get(BASE + "/egg").status_code == 401
    assert client.post(
        BASE + "/egg",
        json={"expected": {}, "value": {}}
    ).status_code == 401
    assert db.calls == []


def test_permission_lookup_failure(env):
    app, client, db = env
    db.lookup_error = True
    assert client.get(BASE + "/egg").status_code == 503
    assert db.calls == []


def test_permission_revocation(env):
    app, client, db = env
    assert client.get(BASE + "/egg").status_code == 200
    db.allowed = False
    assert client.get(BASE + "/egg").status_code == 403
    assert len(db.calls) == 1


def test_admin_id_spoof_rejected(env):
    app, client, db = env
    response = client.post(BASE + "/egg", json={
        "expected": {},
        "value": {},
        "p_admin_id": 999
    })
    assert response.status_code == 422
    assert db.calls == []


def test_admin_identity_from_session(env):
    app, client, db = env
    response = client.post(BASE + "/egg", json={
        "expected": {"config_version": 1},
        "value": {"purchase_enabled": False}
    })
    assert response.status_code == 200
    name, params = db.calls[0]
    assert name == "admin_operating_publish"
    assert params["p_admin_id"] == 101
    assert params["p_expected"] == {"config_version": 1}


@pytest.mark.parametrize("price", [0, -1, True, "10"])
def test_invalid_shop_price(env, price):
    app, client, db = env
    response = client.post(BASE + "/shop/care", json={
        "key": "test_item",
        "expected": 1,
        "price": price,
        "enabled": False
    })
    assert response.status_code == 422
    assert db.calls == []


def test_version_conflict_mapping(env):
    app, client, db = env
    db.reply = {"ok": False, "reason": "version_conflict"}
    response = client.post(BASE + "/egg", json={
        "expected": {}, "value": {}
    })
    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == "version_conflict"


def test_rpc_admin_denial_mapping(env):
    app, client, db = env
    db.reply = {"ok": False, "reason": "admin_required"}
    assert client.get(BASE + "/egg").status_code == 403


def test_invalid_rpc_response(env):
    app, client, db = env
    db.reply = {"unexpected": True}
    assert client.get(BASE + "/egg").status_code == 503


def test_shop_activation_blocked(env):
    app, client, db = env
    response = client.post(BASE + "/shop/activation", json={
        "key": "test_item",
        "expected": 1,
        "enabled": True
    })
    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == (
        "asset_verifier_not_configured"
    )
    assert db.calls == []


def test_shop_asset_verification_spoof(env):
    app, client, db = env
    response = client.post(BASE + "/shop/activation", json={
        "key": "test_item",
        "expected": 1,
        "enabled": True,
        "assets_verified": True
    })
    assert response.status_code == 422
    assert db.calls == []


def test_shop_deactivation_safe_parameters(env):
    app, client, db = env
    response = client.post(BASE + "/shop/activation", json={
        "key": "test_item",
        "expected": 1,
        "enabled": False
    })
    assert response.status_code == 200
    name, params = db.calls[0]
    assert name == "admin_shop_activate_product"
    assert params["p_enabled"] is False
    assert params["p_assets_verified"] is False


def test_invalid_system_timestamp(env):
    app, client, db = env
    response = client.post(BASE + "/system/save", json={
        "expected": "invalid-timestamp-value",
        "enabled": False
    })
    assert response.status_code == 422
    assert db.calls == []
