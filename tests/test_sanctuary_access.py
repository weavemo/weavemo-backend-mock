from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from main import app
from db.database import get_supabase
from dependencies.auth import get_current_user
from routers import decor
from schemas.world_map import CATALOG
from services.sanctuary_access import check_sanctuary_access


USER = 101
OTHER = 202
SID = "11111111-1111-4111-8111-111111111111"


class FakeDB:
    def __init__(self):
        self.settings = [{"enabled": True}]
        self.sanctuaries = []
        self.calls = []
        self.filters = {}
        self.current = None
        self.error_table = None
        self.forced_rows = None
        self.writes = []
        self.payload = None

    def table(self, name):
        self.current = name
        self.filters = {}
        self.payload = None
        self.calls.append(("table", name))
        return self

    def select(self, columns):
        self.calls.append(("select", columns))
        return self

    def eq(self, key, value):
        self.filters[key] = value
        self.calls.append(("eq", key, value))
        return self

    def limit(self, count):
        return self

    def upsert(self, payload, on_conflict):
        assert self.current == "decor_cabins"
        assert on_conflict == "user_id,destination"
        self.payload = deepcopy(payload)
        return self

    def execute(self):
        if self.current == self.error_table:
            raise RuntimeError("private database details")

        if self.current == "world_v2_settings":
            data = self.settings

        elif self.current == "world_sanctuaries":
            if self.forced_rows is not None:
                data = self.forced_rows
            else:
                data = [
                    row for row in self.sanctuaries
                    if all(
                        row.get(key) == value
                        for key, value in self.filters.items()
                    )
                ]

        elif self.current == "decor_cabins":
            if self.payload is not None:
                self.writes.append(self.payload)
            data = []

        else:
            raise AssertionError(self.current)

        return SimpleNamespace(data=deepcopy(data))


def owned(destination="airplane", user=USER):
    return {
        "id": SID,
        "user_id": user,
        "destination_key": destination,
    }


def unexpected_legacy(*args):
    raise AssertionError("V2 must not use legacy journey")


@pytest.fixture
def context(monkeypatch):
    db = FakeDB()
    identity = {"user_id": USER}
    previous = dict(app.dependency_overrides)

    app.dependency_overrides[get_supabase] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity

    monkeypatch.setattr(
        decor, "journey_public_state", unexpected_legacy
    )

    try:
        with TestClient(app) as client:
            yield client, db, identity
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def request(client, method, destination, **kwargs):
    if method == "PUT":
        kwargs["json"] = decor.default_state(destination)

    return client.request(
        method, f"/world/decor/{destination}", **kwargs
    )


@pytest.mark.parametrize("method", ["GET", "PUT"])
@pytest.mark.parametrize("destination,decor_key", CATALOG)
def test_owned_access(
    context, method, destination, decor_key
):
    client, db, _ = context
    db.sanctuaries = [owned(destination)]

    response = request(client, method, decor_key)

    assert response.status_code == 200
    assert ("eq", "user_id", USER) in db.calls
    assert ("eq", "destination_key", destination) in db.calls

    if method == "PUT":
        assert len(db.writes) == 1
        assert db.writes[0]["user_id"] == USER
        assert db.writes[0]["destination"] == decor_key
    else:
        assert not db.writes


@pytest.mark.parametrize("method", ["GET", "PUT"])
@pytest.mark.parametrize(
    "case", ["none", "other_user", "other_destination"]
)
def test_unowned_access(context, method, case):
    client, db, _ = context

    if case == "other_user":
        db.sanctuaries = [owned(user=OTHER)]
    elif case == "other_destination":
        db.sanctuaries = [owned("train_station")]

    response = request(
        client, method, "airplane",
        params={"user_id": OTHER, "enabled": "false"},
    )

    assert response.status_code == 403
    assert not db.writes
    assert ("table", "decor_cabins") not in db.calls


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_multiple_sanctuaries(context, method):
    client, db, _ = context
    db.sanctuaries = [
        owned("airplane"),
        {
            **owned("train_station"),
            "id": "22222222-2222-4222-8222-222222222222",
        },
    ]

    assert request(client, method, "airplane").status_code == 200
    assert request(client, method, "station").status_code == 200
    assert request(client, method, "cruise").status_code == 403


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_account_switch(context, method):
    client, db, identity = context
    db.sanctuaries = [owned()]

    assert request(client, method, "airplane").status_code == 200

    db.writes.clear()
    identity["user_id"] = OTHER

    assert request(client, method, "airplane").status_code == 403
    assert not db.writes


@pytest.mark.parametrize("method", ["GET", "PUT"])
@pytest.mark.parametrize("arrived", [False, True])
def test_legacy_preserved(context, monkeypatch, method, arrived):
    client, db, _ = context
    db.settings = [{"enabled": False}]
    calls = []

    def legacy(database, user_id):
        calls.append(user_id)
        return {"arrived": arrived, "region": 2}

    monkeypatch.setattr(decor, "journey_public_state", legacy)

    response = request(client, method, "station")

    assert response.status_code == (200 if arrived else 403)
    assert calls == [USER]
    assert ("table", "world_sanctuaries") not in db.calls


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_legacy_wrong_region(context, monkeypatch, method):
    client, db, _ = context
    db.settings = [{"enabled": False}]

    monkeypatch.setattr(
        decor, "journey_public_state",
        lambda *args: {"arrived": True, "region": 1},
    )

    assert request(client, method, "station").status_code == 403
    assert not db.writes


@pytest.mark.parametrize(
    "settings",
    [
        None, [], {}, [{}],
        [{"enabled": None}],
        [{"enabled": 0}],
        [{"enabled": "false"}],
        [{"enabled": False}, {"enabled": True}],
    ],
)
@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_invalid_settings(context, method, settings):
    client, db, _ = context
    db.settings = settings

    response = request(client, method, "airplane")

    assert response.status_code == 503
    assert not db.writes
    assert ("table", "decor_cabins") not in db.calls


@pytest.mark.parametrize(
    "rows",
    [
        {},
        [None],
        [owned(), owned()],
        [owned(user=OTHER)],
        [owned("barn")],
        [{**owned(), "id": "invalid"}],
        [{**owned(), "user_id": "101"}],
    ],
)
@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_invalid_ownership(context, method, rows):
    client, db, _ = context
    db.forced_rows = rows

    response = request(client, method, "airplane")

    assert response.status_code == 503
    assert not db.writes
    assert ("table", "decor_cabins") not in db.calls


@pytest.mark.parametrize(
    "table", ["world_v2_settings", "world_sanctuaries"]
)
@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_database_failure(context, caplog, method, table):
    client, db, _ = context
    db.error_table = table

    response = request(client, method, "airplane")

    assert response.status_code == 503
    assert "private database details" not in response.text
    assert "private database details" not in caplog.text
    assert response.headers["cache-control"] == "private, no-store"
    assert not db.writes


@pytest.mark.parametrize("user_id", [None, True, 0, -1, "101", 2**63])
def test_invalid_identity(user_id):
    db = FakeDB()

    with pytest.raises(HTTPException) as error:
        check_sanctuary_access(
            db, user_id, "airplane", unexpected_legacy
        )

    assert error.value.status_code == 503
    assert not db.calls


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_auth_required(context, method):
    client, db, _ = context
    app.dependency_overrides.pop(get_current_user)

    response = request(client, method, "airplane")

    assert response.status_code in (401, 403)
    assert not db.calls


def test_invalid_destination(context):
    client, db, _ = context

    response = client.get("/world/decor/unknown")

    assert response.status_code == 422
    assert not db.calls


def test_save_destination_mismatch(context):
    client, db, _ = context
    db.sanctuaries = [owned()]

    response = client.put(
        "/world/decor/airplane",
        json=decor.default_state("station"),
    )

    assert response.status_code == 422
    assert not db.writes


def test_locked_zone_protection(context):
    client, db, _ = context
    db.sanctuaries = [owned()]

    body = decor.default_state("airplane")
    body["unlockedZones"].append("zone-4")

    response = client.put(
        "/world/decor/airplane", json=body
    )

    assert response.status_code == 422
    assert not db.writes
