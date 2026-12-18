"""World map API and response validation tests."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from main import app
from db.database import get_supabase
from dependencies.auth import get_current_user
from schemas.world_map import CATALOG


URL = "/world/map"
NOW = "2026-12-12T12:00:00+00:00"
BIRD = "11111111-1111-4111-8111-111111111111"
SANCTUARY = "22222222-2222-4222-8222-222222222222"
JOURNEY = "33333333-3333-4333-8333-333333333333"


def make_payload(enabled=False, settled=False):
    payload = {
        "schema_version": 1,
        "enabled": enabled,
        "map_unlocked": enabled and settled,
        "sanctuary_count": int(settled),
        "resident_bird_count": int(settled),
        "collected_species_count": int(settled),
        "destinations": [
            {
                "destination_key": key,
                "decor_key": decor,
                "name_ko": key,
                "name_en": key,
                "sort_order": index + 1,
                "settled": settled and index == 0,
            }
            for index, (key, decor) in enumerate(CATALOG)
        ],
        "sanctuaries": [],
        "completed_journeys": [],
        "exploration_eligibility": None,
        "server_now": NOW,
    }

    if settled:
        payload["sanctuaries"] = [{
            "sanctuary_id": SANCTUARY,
            "destination_key": "airplane",
            "discovered_at": NOW,
            "settled_at": NOW,
            "residents": [{
                "lifecycle_id": BIRD,
                "species_key": "chick",
                "nickname": None,
                "growth_phase": 6,
                "settled_at": NOW,
            }],
            "restoration": None,
            "sanctuary_level": None,
        }]

        payload["completed_journeys"] = [{
            "journey_id": JOURNEY,
            "lifecycle_id": BIRD,
            "region": 1,
            "distance": 18,
            "started_at": NOW,
            "completed_at": NOW,
            "arrivals": [{
                "region": 1,
                "destination_key": "airplane",
                "discovered_at": NOW,
                "decision": "settled",
                "decided_at": NOW,
            }],
        }]

    return payload


class FakeDB:
    def __init__(self):
        self.calls = []
        self.payload = make_payload()
        self.error = None

    def rpc(self, name, params):
        self.calls.append((name, deepcopy(params)))
        return self

    def execute(self):
        if self.error:
            raise self.error

        return SimpleNamespace(data=deepcopy(self.payload))

    def table(self, name):
        raise AssertionError("Unexpected table access")


@pytest.fixture
def context():
    db = FakeDB()
    identity = {"user_id": 101}
    previous = dict(app.dependency_overrides)

    app.dependency_overrides[get_supabase] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity

    try:
        with TestClient(app) as client:
            yield client, db, identity
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("settled", [False, True])
def test_map_states(context, enabled, settled):
    client, db, _ = context
    db.payload = make_payload(enabled, settled)

    response = client.get(URL)

    assert response.status_code == 200
    data = response.json()

    assert data["enabled"] is enabled
    assert data["map_unlocked"] is (enabled and settled)
    assert len(data["destinations"]) == 8
    assert data["sanctuary_count"] == int(settled)
    assert data["exploration_eligibility"] is None
    assert response.headers["cache-control"] == "private, no-store"
    assert db.calls == [
        ("get_world_map_v2", {"p_user_id": 101})
    ]


def test_identity_isolation(context):
    client, db, identity = context

    db.payload = make_payload(True, True)
    first = client.get(URL, params={"user_id": 999})

    identity["user_id"] = 202
    db.payload = make_payload(True, False)

    second = client.request(
        "GET", URL,
        json={"user_id": 101, "p_user_id": 101},
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["sanctuary_count"] == 1
    assert second.json()["sanctuaries"] == []

    assert db.calls == [
        ("get_world_map_v2", {"p_user_id": 101}),
        ("get_world_map_v2", {"p_user_id": 202}),
    ]


def test_multiple_residents(context):
    client, db, _ = context
    db.payload = make_payload(True, True)

    bird = deepcopy(
        db.payload["sanctuaries"][0]["residents"][0]
    )

    bird["lifecycle_id"] = (
        "44444444-4444-4444-8444-444444444444"
    )

    db.payload["sanctuaries"][0]["residents"].append(bird)
    db.payload["resident_bird_count"] = 2

    response = client.get(URL)

    assert response.status_code == 200
    assert response.json()["resident_bird_count"] == 2
    assert response.json()["collected_species_count"] == 1


@pytest.mark.parametrize("token", [None, "invalid-token"])
def test_auth_required(context, token):
    client, db, _ = context
    app.dependency_overrides.pop(get_current_user)

    headers = (
        {"Authorization": f"Bearer {token}"}
        if token else {}
    )

    response = client.get(URL, headers=headers)

    assert response.status_code in (401, 403)
    assert db.calls == []


@pytest.mark.parametrize(
    "user_id", [None, True, 0, -1, "101", 2**63]
)
def test_invalid_identity(context, user_id):
    client, db, identity = context
    identity["user_id"] = user_id

    assert client.get(URL).status_code == 503
    assert db.calls == []


@pytest.mark.parametrize("payload", [None, [], {}, "invalid"])
def test_invalid_payload(context, payload):
    client, db, _ = context
    db.payload = payload

    assert client.get(URL).status_code == 503


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", 2),
        ("enabled", "true"),
        ("map_unlocked", False),
        ("sanctuary_count", 2),
        ("resident_bird_count", 2),
        ("collected_species_count", 2),
        ("exploration_eligibility", True),
        ("private_field", "secret"),
    ],
)
def test_invalid_contract(context, field, value):
    client, db, _ = context
    db.payload = make_payload(True, True)
    db.payload[field] = value

    assert client.get(URL).status_code == 503


@pytest.mark.parametrize(
    "problem",
    [
        "missing_destination",
        "wrong_decor_key",
        "ownership_mismatch",
        "duplicate_resident",
        "immature_resident",
        "empty_sanctuary",
        "wrong_arrival",
        "orphan_journey",
        "unimplemented_level",
    ],
)
def test_nested_validation(context, problem):
    client, db, _ = context
    db.payload = make_payload(True, True)

    data = db.payload
    sanctuary = data["sanctuaries"][0]
    journey = data["completed_journeys"][0]

    if problem == "missing_destination":
        data["destinations"].pop()
    elif problem == "wrong_decor_key":
        data["destinations"][0]["decor_key"] = "barn"
    elif problem == "ownership_mismatch":
        data["destinations"][0]["settled"] = False
    elif problem == "duplicate_resident":
        sanctuary["residents"].append(
            deepcopy(sanctuary["residents"][0])
        )
        data["resident_bird_count"] = 2
    elif problem == "immature_resident":
        sanctuary["residents"][0]["growth_phase"] = 3
    elif problem == "empty_sanctuary":
        sanctuary["residents"] = []
    elif problem == "wrong_arrival":
        journey["arrivals"][0]["destination_key"] = "barn"
    elif problem == "orphan_journey":
        journey["lifecycle_id"] = JOURNEY
    elif problem == "unimplemented_level":
        sanctuary["sanctuary_level"] = 5

    assert client.get(URL).status_code == 503


def test_database_failure(context, caplog):
    client, db, _ = context
    db.error = RuntimeError("private database details")

    response = client.get(URL)

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Could not load world map"
    }
    assert response.headers["cache-control"] == "private, no-store"
    assert "private database details" not in response.text
    assert "private database details" not in caplog.text


@pytest.mark.parametrize(
    "method", ["POST", "PUT", "PATCH", "DELETE"]
)
def test_read_only(context, method):
    client, db, _ = context

    assert client.request(method, URL).status_code == 405
    assert db.calls == []
