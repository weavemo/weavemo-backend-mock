# tests/test_d37_sanctuary_visits.py

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers.sanctuary_visits import router
from db.database import get_supabase
from dependencies.auth import get_current_user


@pytest.fixture
def env():
    app = FastAPI()
    app.include_router(router, prefix="/sanctuary")
    db = MagicMock()

    app.dependency_overrides[get_supabase] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: {
        "user_id": 101,
        "plan": "free",
    }

    with TestClient(app) as client:
        yield client, db


def test_default_private(env):
    client, db = env
    db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = SimpleNamespace(data=[])

    response = client.get("/sanctuary/settings")
    assert response.status_code == 200
    assert response.json() == {"allow_friends": False}
    assert "no-store" in response.headers["cache-control"]


def test_update_own_settings(env):
    client, db = env

    response = client.put(
        "/sanctuary/settings",
        json={"allow_friends": True, "user_id": 999},
    )

    assert response.status_code == 200
    payload = db.table.return_value.upsert.call_args.args[0]
    assert payload["user_id"] == 101
    assert payload["allow_friends"] is True


def test_invalid_setting(env):
    client, db = env
    response = client.put(
        "/sanctuary/settings",
        json={"allow_friends": "true"},
    )
    assert response.status_code == 422
    db.table.assert_not_called()


def test_allowed_visit(env):
    client, db = env
    snapshot = {
        "owner_id": "202",
        "nickname": "Friend",
        "destination": "airplane",
        "region": 1,
        "decor_state": {"version": 2, "furniture": []},
    }

    db.rpc.return_value.execute.return_value = SimpleNamespace(
        data=snapshot
    )

    response = client.get("/sanctuary/visit/202?p_visitor=999")

    assert response.status_code == 200
    assert response.json() == snapshot
    assert "no-store" in response.headers["cache-control"]

    db.rpc.assert_called_once_with(
        "get_sanctuary_visit_v1",
        {"p_visitor": 101, "p_owner": 202},
    )

    db.table.assert_not_called()


def test_denied_visit(env):
    client, db = env
    db.rpc.return_value.execute.return_value = SimpleNamespace(
        data=None
    )

    response = client.get("/sanctuary/visit/202")

    assert response.status_code == 404
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize("owner", ["0", "-1", "abc", "9223372036854775808"])
def test_invalid_owner(env, owner):
    client, db = env
    assert client.get(f"/sanctuary/visit/{owner}").status_code == 422
    db.rpc.assert_not_called()


def test_no_visitor_write(env):
    client, db = env
    assert client.put("/sanctuary/visit/202", json={}).status_code == 405
    db.rpc.assert_not_called()
    db.table.assert_not_called()
