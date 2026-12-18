from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from main import app
from routers.world_cycle import get_current_user, get_supabase


class FakeDB:
    def __init__(self):
        self.rows = [{"enabled": False}]
        self.calls = []
        self.error = None

    def table(self, name):
        self.calls.append(("table", name))
        assert name == "world_v2_settings"
        return self

    def select(self, columns):
        self.calls.append(("select", columns))
        assert columns == "enabled"
        return self

    def eq(self, column, value):
        self.calls.append(("eq", column, value))
        assert (column, value) == ("key", "default")
        return self

    def execute(self):
        self.calls.append(("execute",))
        if self.error:
            raise self.error
        return SimpleNamespace(data=self.rows)

    def rpc(self, *args, **kwargs):
        raise AssertionError("Status must not call cycle RPC")


@pytest.fixture
def context():
    db = FakeDB()
    original = dict(app.dependency_overrides)

    app.dependency_overrides[get_supabase] = lambda: db
    app.dependency_overrides[get_current_user] = (
        lambda: {"user_id": 101}
    )

    try:
        with TestClient(app) as client:
            yield client, db
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)


URL = "/world/cycle/status"


@pytest.mark.parametrize("enabled", [False, True])
def test_status(context, enabled):
    client, db = context
    db.rows = [{"enabled": enabled}]

    response = client.get(URL)

    assert response.status_code == 200
    assert response.json() == {"enabled": enabled}
    assert response.headers["cache-control"] == "private, no-store"

    assert db.calls == [
        ("table", "world_v2_settings"),
        ("select", "enabled"),
        ("eq", "key", "default"),
        ("execute",),
    ]


@pytest.mark.parametrize(
    "rows",
    [
        None,
        [],
        {},
        [{}],
        [{"enabled": None}],
        [{"enabled": 0}],
        [{"enabled": "false"}],
        [{"enabled": False}, {"enabled": True}],
    ],
)
def test_invalid_settings(context, rows):
    client, db = context
    db.rows = rows

    response = client.get(URL)

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Could not load world cycle status"
    }
    assert response.headers["cache-control"] == "private, no-store"


def test_database_error(context):
    client, db = context
    db.error = RuntimeError("private database details")

    response = client.get(URL)

    assert response.status_code == 503
    assert "private database details" not in response.text
    assert response.headers["cache-control"] == "private, no-store"


def test_authentication_required(context):
    client, db = context

    app.dependency_overrides.pop(get_current_user)

    response = client.get(URL)

    assert response.status_code in (401, 403)
    assert db.calls == []


@pytest.mark.parametrize(
    "user_id",
    [None, True, 0, -1, "101", 2**63],
)
def test_invalid_identity(context, user_id):
    client, db = context

    app.dependency_overrides[get_current_user] = (
        lambda: {"user_id": user_id}
    )

    response = client.get(URL)

    assert response.status_code == 503
    assert db.calls == []


@pytest.mark.parametrize(
    "method",
    ["POST", "PUT", "PATCH", "DELETE"],
)
def test_read_only_endpoint(context, method):
    client, db = context

    response = client.request(method, URL)

    assert response.status_code == 405
    assert db.calls == []


def test_query_cannot_override_setting(context):
    client, db = context

    response = client.get(
        URL,
        params={"enabled": "true", "user_id": 999},
    )

    assert response.status_code == 200
    assert response.json() == {"enabled": False}
