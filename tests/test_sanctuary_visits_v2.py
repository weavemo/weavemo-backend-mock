from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from routers.sanctuary_visits import router
from db.database import get_supabase
from dependencies.auth import get_current_user


SID = str(uuid4())
SID2 = str(uuid4())
LID = str(uuid4())

LIST = "/sanctuary/v2/visit/202"
DETAIL = f"{LIST}/{SID}"


def list_payload():
    return {
        "owner_id": "202",
        "nickname": "Friend",
        "sanctuaries": [
            {
                "sanctuary_id": SID,
                "destination_key": "airplane",
                "decor_key": "airplane",
                "name_ko": "Airplane",
                "name_en": "Airplane",
                "resident_bird_count": 1,
            },
            {
                "sanctuary_id": SID2,
                "destination_key": "train_station",
                "decor_key": "station",
                "name_ko": "Station",
                "name_en": "Station",
                "resident_bird_count": 2,
            },
        ],
    }


def detail_payload():
    return {
        "owner_id": "202",
        "nickname": "Friend",
        "sanctuary_id": SID,
        "destination_key": "airplane",
        "destination": "airplane",
        "name_ko": "Airplane",
        "name_en": "Airplane",
        "read_only": True,
        "decor_state": {"version": 2, "furniture": []},
        "residents": [
            {
                "lifecycle_id": LID,
                "species_key": "swan",
                "nickname": None,
                "growth_phase": 6,
            },
        ],
    }


@pytest.fixture
def env():
    app = FastAPI()
    app.include_router(router, prefix="/sanctuary")

    db = MagicMock()
    identity = {"user_id": 101, "plan": "free"}

    app.dependency_overrides[get_supabase] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity

    with TestClient(app) as client:
        yield client, db, identity, app


def set_result(db, data):
    db.rpc.return_value.execute.return_value = SimpleNamespace(
        data=data
    )


def test_list_multiple_sanctuaries(env):
    client, db, _, _ = env
    payload = list_payload()
    set_result(db, payload)

    response = client.get(LIST)

    assert response.status_code == 200
    assert response.json() == payload
    assert "no-store" in response.headers["cache-control"]

    db.rpc.assert_called_once_with(
        "list_sanctuary_visits_v2",
        {"p_visitor": 101, "p_owner": 202},
    )
    db.table.assert_not_called()


def test_selected_sanctuary(env):
    client, db, _, _ = env
    payload = detail_payload()
    set_result(db, payload)

    response = client.get(DETAIL)

    assert response.status_code == 200
    assert response.json() == payload
    assert "no-store" in response.headers["cache-control"]

    db.rpc.assert_called_once_with(
        "get_sanctuary_visit_v2",
        {
            "p_visitor": 101,
            "p_owner": 202,
            "p_sanctuary_id": SID,
        },
    )
    db.table.assert_not_called()


def test_station_decor_mapping(env):
    client, db, _, _ = env
    payload = detail_payload()
    payload["destination_key"] = "train_station"
    payload["destination"] = "station"
    set_result(db, payload)

    assert client.get(DETAIL).status_code == 200


def test_null_decoration_allowed(env):
    client, db, _, _ = env
    payload = detail_payload()
    payload["decor_state"] = None
    set_result(db, payload)

    assert client.get(DETAIL).status_code == 200


@pytest.mark.parametrize("path", [LIST, DETAIL])
def test_denied_visit(env, path):
    client, db, _, _ = env
    set_result(db, None)

    response = client.get(path)

    assert response.status_code == 404
    assert "no-store" in response.headers["cache-control"]
    assert response.json()["detail"] == "Sanctuary unavailable"


@pytest.mark.parametrize("path", [LIST, DETAIL])
def test_spoofed_visitor_ignored(env, path):
    client, db, _, _ = env

    set_result(
        db,
        list_payload() if path == LIST else detail_payload()
    )

    response = client.get(
        path + "?p_visitor=999&user_id=999&owner_id=999"
    )

    assert response.status_code == 200
    params = db.rpc.call_args.args[1]
    assert params["p_visitor"] == 101
    assert params["p_owner"] == 202


@pytest.mark.parametrize("path", [LIST, DETAIL])
def test_account_switch(env, path):
    client, db, identity, _ = env
    identity["user_id"] = 303
    set_result(db, None)

    assert client.get(path).status_code == 404
    assert db.rpc.call_args.args[1]["p_visitor"] == 303


@pytest.mark.parametrize("path", [LIST, DETAIL])
def test_self_visit_denied(env, path):
    client, db, identity, _ = env
    identity["user_id"] = 202

    assert client.get(path).status_code == 404
    db.rpc.assert_not_called()


@pytest.mark.parametrize(
    "identity",
    [None, True, 0, -1, 1.5, "abc", 9223372036854775808],
)
def test_invalid_identity(env, identity):
    client, db, current, _ = env
    current["user_id"] = identity

    assert client.get(LIST).status_code == 401
    db.rpc.assert_not_called()


@pytest.mark.parametrize("path", [LIST, DETAIL])
def test_auth_required(env, path):
    client, db, _, app = env

    def denied():
        raise HTTPException(status_code=401)

    app.dependency_overrides[get_current_user] = denied

    assert client.get(path).status_code == 401
    db.rpc.assert_not_called()


@pytest.mark.parametrize(
    "owner", ["0", "-1", "abc", "9223372036854775808"]
)
def test_invalid_owner(env, owner):
    client, db, _, _ = env

    assert client.get(
        f"/sanctuary/v2/visit/{owner}"
    ).status_code == 422

    db.rpc.assert_not_called()


def test_invalid_sanctuary_uuid(env):
    client, db, _, _ = env

    assert client.get(
        LIST + "/invalid"
    ).status_code == 422

    db.rpc.assert_not_called()


@pytest.mark.parametrize("path", [LIST, DETAIL])
def test_database_error_sanitized(env, path):
    client, db, _, _ = env
    db.rpc.side_effect = RuntimeError("PRIVATE_DATABASE_ERROR")

    response = client.get(path)

    assert response.status_code == 503
    assert "PRIVATE_DATABASE_ERROR" not in response.text
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize(
    "payload", [{}, [], True, "invalid", 123]
)
def test_invalid_rpc_payload(env, payload):
    client, db, _, _ = env
    set_result(db, payload)

    assert client.get(LIST).status_code == 503


@pytest.mark.parametrize(
    "case",
    [
        "wrong_owner",
        "empty_list",
        "duplicate_id",
        "duplicate_destination",
        "invalid_uuid",
        "invalid_decor_key",
        "negative_count",
        "boolean_count",
        "missing_field",
    ],
)
def test_invalid_list_contract(env, case):
    client, db, _, _ = env
    payload = list_payload()
    item = payload["sanctuaries"][0]

    if case == "wrong_owner":
        payload["owner_id"] = "999"
    elif case == "empty_list":
        payload["sanctuaries"] = []
    elif case == "duplicate_id":
        payload["sanctuaries"][1]["sanctuary_id"] = SID
    elif case == "duplicate_destination":
        payload["sanctuaries"][1]["destination_key"] = "airplane"
        payload["sanctuaries"][1]["decor_key"] = "airplane"
    elif case == "invalid_uuid":
        item["sanctuary_id"] = "invalid"
    elif case == "invalid_decor_key":
        item["decor_key"] = "station"
    elif case == "negative_count":
        item["resident_bird_count"] = -1
    elif case == "boolean_count":
        item["resident_bird_count"] = True
    elif case == "missing_field":
        del item["name_en"]

    set_result(db, payload)
    assert client.get(LIST).status_code == 503


@pytest.mark.parametrize(
    "case",
    [
        "wrong_owner",
        "wrong_sanctuary",
        "read_only_false",
        "read_only_string",
        "invalid_decor",
        "invalid_mapping",
        "empty_residents",
        "duplicate_resident",
        "invalid_lifecycle",
        "invalid_species",
        "invalid_phase",
        "missing_field",
    ],
)
def test_invalid_detail_contract(env, case):
    client, db, _, _ = env
    payload = detail_payload()
    bird = payload["residents"][0]

    if case == "wrong_owner":
        payload["owner_id"] = "999"
    elif case == "wrong_sanctuary":
        payload["sanctuary_id"] = SID2
    elif case == "read_only_false":
        payload["read_only"] = False
    elif case == "read_only_string":
        payload["read_only"] = "true"
    elif case == "invalid_decor":
        payload["decor_state"] = []
    elif case == "invalid_mapping":
        payload["destination"] = "station"
    elif case == "empty_residents":
        payload["residents"] = []
    elif case == "duplicate_resident":
        payload["residents"].append(deepcopy(bird))
    elif case == "invalid_lifecycle":
        bird["lifecycle_id"] = "invalid"
    elif case == "invalid_species":
        bird["species_key"] = ""
    elif case == "invalid_phase":
        bird["growth_phase"] = 5
    elif case == "missing_field":
        del payload["read_only"]

    set_result(db, payload)
    assert client.get(DETAIL).status_code == 503


def test_list_private_fields_not_exposed(env):
    client, db, _, _ = env
    payload = list_payload()
    payload["email"] = "private@example.invalid"
    payload["sanctuaries"][0]["internal_data"] = "private"
    set_result(db, payload)

    response = client.get(LIST)

    assert response.status_code == 200
    assert response.json() == list_payload()


def test_detail_private_fields_not_exposed(env):
    client, db, _, _ = env
    payload = detail_payload()
    payload["email"] = "private@example.invalid"
    payload["residents"][0]["energy"] = 99
    set_result(db, payload)

    response = client.get(DETAIL)

    assert response.status_code == 200
    assert response.json() == detail_payload()


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("path", [LIST, DETAIL])
def test_visit_is_read_only(env, method, path):
    client, db, _, _ = env

    response = client.request(method, path, json={})

    assert response.status_code == 405
    db.rpc.assert_not_called()
    db.table.assert_not_called()


def test_permission_revocation_not_cached(env):
    client, db, _, _ = env
    db.rpc.return_value.execute.side_effect = [
        SimpleNamespace(data=detail_payload()),
        SimpleNamespace(data=None),
    ]

    assert client.get(DETAIL).status_code == 200
    assert client.get(DETAIL).status_code == 404
    assert db.rpc.call_count == 2
