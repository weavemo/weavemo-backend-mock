from uuid import uuid4
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import routers.world_cycle as wc


L = str(uuid4())
R = str(uuid4())
C = str(uuid4())


class FakeDB:
    def __init__(self):
        self.calls = []
        self.fail = False

    def rpc(self, name, params):
        self.calls.append((name, params))
        return self

    def execute(self):
        if self.fail:
            raise RuntimeError("Simulated DB failure")
        return SimpleNamespace(data={"ok": True})


@pytest.fixture
def env():
    app = FastAPI()
    app.include_router(wc.router)

    db = FakeDB()

    app.dependency_overrides[wc.get_current_user] = (
        lambda: {"user_id": 42}
    )
    app.dependency_overrides[wc.get_supabase] = lambda: db

    return app, TestClient(app), db


def path(app, suffix, method):
    matches = [
        r.path for r in app.routes
        if r.path.endswith(suffix)
        and method in getattr(r, "methods", set())
    ]
    assert len(matches) == 1, matches
    return matches[0]


CASES = [
    (
        "GET", "/egg/eligibility", None,
        "get_world_egg_eligibility_v2", {}
    ),
    (
        "POST", "/egg/acquire",
        {
            "request_id": R,
            "acquisition_type": "free",
            "expected_price": 0,
            "config_version": 1,
        },
        "acquire_world_egg_v2",
        {
            "p_request_id": R,
            "p_acquisition_type": "free",
            "p_expected_price": 0,
            "p_expected_config_version": 1,
        }
    ),
    (
        "POST", "/egg/acquire",
        {
            "request_id": R,
            "acquisition_type": "purchase",
            "expected_price": 110,
            "config_version": 2,
        },
        "acquire_world_egg_v2",
        {
            "p_request_id": R,
            "p_acquisition_type": "purchase",
            "p_expected_price": 110,
            "p_expected_config_version": 2,
        }
    ),
    (
        "GET", "/v2/companion/growth", None,
        "get_companion_growth_status_v2",
        {"p_lifecycle_id": L}
    ),
    (
        "POST", "/v2/companion/warm",
        {"lifecycle_id": L, "tz_offset_min": -420},
        "warm_my_companion_v2",
        {"p_lifecycle_id": L, "p_tz_offset_min": -420}
    ),
    (
        "POST", "/v2/companion/growth/heartbeat",
        {
            "lifecycle_id": L,
            "connection_id": C,
            "tz_offset_min": -420,
            "active": True,
        },
        "heartbeat_companion_growth_v2",
        {
            "p_lifecycle_id": L,
            "p_connection_id": C,
            "p_tz_offset_min": -420,
            "p_active": True,
        }
    ),
    (
        "POST", "/v2/companion/hatch",
        {"lifecycle_id": L},
        "hatch_my_companion_v2",
        {"p_lifecycle_id": L}
    ),
    (
        "POST", "/v2/companion/blankets/install",
        {
            "lifecycle_id": L,
            "slot_number": 1,
            "request_id": R,
        },
        "install_companion_blanket_v2",
        {
            "p_lifecycle_id": L,
            "p_slot_number": 1,
            "p_request_id": R,
        }
    ),
    (
        "POST", "/v2/companion/lamp/install",
        {"lifecycle_id": L},
        "install_companion_lamp_v2",
        {"p_lifecycle_id": L}
    ),
    (
        "GET", "/v2/companion/care", None,
        "get_companion_energy_status_local_v1",
        {"p_tz_offset_min": -420}
    ),
    (
        "POST", "/v2/companion/care",
        {
            "lifecycle_id": L,
            "request_id": R,
            "action": "sleep",
            "tz_offset_min": -420,
        },
        "perform_companion_care_v1",
        {
            "p_lifecycle_id": L,
            "p_request_id": R,
            "p_action": "sleep",
            "p_tz_offset_min": -420,
        }
    ),
    (
        "POST", "/v2/friends/{target_user_id}/warm",
        {"lifecycle_id": L},
        "help_friend_companion_v2",
        {"p_actor": 42, "p_target": 43, "p_lifecycle_id": L}
    ),
]


@pytest.mark.parametrize(
    "method,suffix,body,rpc,params", CASES
)
def test_rpc_contract(env, method, suffix, body, rpc, params):
    app, client, db = env

    url = path(app, suffix, method)
    url = url.replace("{target_user_id}", "43")

    if method == "GET":
        query = {}

        if suffix.endswith("/growth"):
            query["lifecycle_id"] = L

        if suffix.endswith("/care"):
            query["tz_offset_min"] = -420

        response = client.get(url, params=query)
    else:
        response = client.post(url, json=body)

    assert response.status_code == 200, response.text

    expected = dict(params)

    if rpc != "help_friend_companion_v2":
        expected["p_user_id"] = 42

    assert db.calls == [(rpc, expected)]
    assert response.headers["cache-control"] == "private, no-store"

    if rpc == "get_companion_energy_status_local_v1":
        assert response.json() == {"progress": {"ok": True}}
    else:
        assert response.json() == {"ok": True}


INVALID_CASES = [
    ("/v2/companion/hatch", {}),
    ("/v2/companion/hatch", {"lifecycle_id": "invalid"}),
    (
        "/v2/companion/hatch",
        {"lifecycle_id": L, "user_id": 999}
    ),
    (
        "/v2/companion/warm",
        {"lifecycle_id": L, "tz_offset_min": 841}
    ),
    (
        "/v2/companion/growth/heartbeat",
        {"lifecycle_id": L, "active": True}
    ),
    (
        "/v2/companion/blankets/install",
        {"lifecycle_id": L, "request_id": R, "slot_number": 0}
    ),
    (
        "/v2/companion/care",
        {"lifecycle_id": L, "request_id": R, "action": "invalid"}
    ),
    (
        "/egg/acquire",
        {
            "request_id": R,
            "acquisition_type": "free",
            "expected_price": 100,
            "config_version": 1,
        }
    ),
    (
        "/egg/acquire",
        {
            "request_id": R,
            "acquisition_type": "purchase",
            "expected_price": -1,
            "config_version": 1,
        }
    ),
    (
        "/egg/acquire",
        {
            "request_id": R,
            "acquisition_type": "purchase",
            "expected_price": 100,
            "config_version": 0,
        }
    ),
]


@pytest.mark.parametrize("suffix,body", INVALID_CASES)
def test_invalid_request_no_rpc(env, suffix, body):
    app, client, db = env
    response = client.post(
        path(app, suffix, "POST"), json=body
    )
    assert response.status_code == 422, response.text
    assert db.calls == []


def test_friend_self_help_blocked(env):
    app, client, db = env
    url = path(
        app, "/v2/friends/{target_user_id}/warm", "POST"
    ).replace("{target_user_id}", "42")

    response = client.post(url, json={"lifecycle_id": L})
    assert response.status_code == 422
    assert db.calls == []


def test_auth_dependency_required(env):
    app, client, db = env

    def deny():
        raise HTTPException(status_code=401)

    app.dependency_overrides[wc.get_current_user] = deny

    response = client.post(
        path(app, "/v2/companion/hatch", "POST"),
        json={"lifecycle_id": L},
    )

    assert response.status_code == 401
    assert db.calls == []


def test_db_failure_safe_response(env):
    app, client, db = env
    db.fail = True

    response = client.post(
        path(app, "/v2/companion/hatch", "POST"),
        json={"lifecycle_id": L},
    )

    assert response.status_code == 503
    assert "Simulated DB failure" not in response.text


def test_invalid_energy_timezone(env):
    app, client, db = env

    response = client.get(
        path(app, "/v2/companion/care", "GET"),
        params={"tz_offset_min": -841},
    )

    assert response.status_code == 422
    assert db.calls == []

# W02-C5-7G-6K

def friend_target_url(app, target=43):
    return path(
        app,
        "/v2/friends/{target_user_id}/egg-help-target",
        "GET",
    ).replace("{target_user_id}", str(target))


@pytest.mark.parametrize("already_helped", [False, True])
def test_friend_egg_target_success(env, already_helped):
    app, client, db = env

    payload = {
        "ok": True,
        "lifecycle_id": L,
        "requires_lifecycle": True,
        "already_helped": already_helped,
    }

    db.execute = lambda: SimpleNamespace(
        data={**payload, "selected_species_key": "hidden"}
    )

    response = client.get(friend_target_url(app))

    assert response.status_code == 200
    assert response.json() == payload
    assert response.headers["cache-control"] == "private, no-store"

    assert db.calls == [
        (
            "get_friend_egg_help_target_v2",
            {"p_actor": 42, "p_target": 43},
        )
    ]


@pytest.mark.parametrize("target", [42, 0, -1, 9223372036854775808])
def test_friend_egg_target_invalid(env, target):
    app, client, db = env
    response = client.get(friend_target_url(app, target))
    assert response.status_code == 409
    assert db.calls == []


def test_friend_egg_target_unavailable(env):
    app, client, db = env

    db.execute = lambda: SimpleNamespace(
        data={"ok": False, "reason": "unavailable"}
    )

    response = client.get(friend_target_url(app))

    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == "unavailable"
    assert response.headers["cache-control"] == "private, no-store"


def test_friend_egg_target_invalid_uuid(env):
    app, client, db = env

    db.execute = lambda: SimpleNamespace(data={
        "ok": True,
        "lifecycle_id": "invalid",
        "requires_lifecycle": True,
        "already_helped": False,
    })

    response = client.get(friend_target_url(app))
    assert response.status_code == 503


def test_friend_egg_target_auth_required(env):
    app, client, db = env

    def deny():
        raise HTTPException(status_code=401)

    app.dependency_overrides[wc.get_current_user] = deny

    response = client.get(friend_target_url(app))
    assert response.status_code == 401
    assert db.calls == []


def test_friend_egg_target_db_failure(env):
    app, client, db = env
    db.fail = True

    response = client.get(friend_target_url(app))

    assert response.status_code == 503
    assert "Simulated DB failure" not in response.text


@pytest.mark.parametrize("reason", [
    "lifecycle_changed",
    "care_not_started",
    "warmth_full",
    "ready_to_hatch",
    "unavailable",
])
def test_friend_help_preserves_rejection(env, reason):
    app, client, db = env

    db.execute = lambda: SimpleNamespace(data={
        "ok": False,
        "reason": reason,
    })

    url = path(
        app, "/v2/friends/{target_user_id}/warm", "POST"
    ).replace("{target_user_id}", "43")

    response = client.post(url, json={"lifecycle_id": L})

    assert response.status_code == 200
    assert response.json() == {"ok": False, "reason": reason}
