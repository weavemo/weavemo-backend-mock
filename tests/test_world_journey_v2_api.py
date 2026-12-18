# tests/test_world_journey_v2_api.py
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import adventure as a


JOURNEY = str(uuid4())
LIFECYCLE = str(uuid4())
BASE = f'/adventure/v2/journeys/{JOURNEY}'
GATE = BASE + '/gates/1/1'


def gate_result(status='playing', error=None, revision=0):
    return {
        'error': error,
        'retryReady': False,
        'limitSeconds': 360,
        'changed': True,
        'now': '2026-12-13T12:00:00+00:00',
        'row': {
            'journey_id': JOURNEY,
            'region': 1,
            'gate': 1,
            'status': status,
            'attempt_count': 1,
            'revision': revision,
            'moves': [],
            'deadline_at': '2026-12-13T12:06:00+00:00',
        },
    }


def state_result():
    return {
        'ok': True,
        'journey_id': JOURNEY,
        'lifecycle_id': LIFECYCLE,
        'region': 1,
        'distance': 3,
        'progress': 0.166667,
        'startedAt': '2026-12-10T12:00:00+00:00',
        'completedGates': [],
        'departureRequired': False,
        'destinationReached': False,
        'serverNow': '2026-12-13T12:00:00+00:00',
        'direction': 'private',
        'last_mood_id': 999,
    }


@pytest.fixture
def env():
    db = Mock()
    app = FastAPI()
    app.include_router(a.router, prefix='/adventure')
    app.dependency_overrides[a.get_supabase] = lambda: db
    app.dependency_overrides[a.get_current_user] = (
        lambda: {'user_id': 42}
    )

    with TestClient(app) as client:
        yield client, db


def returns(db, *results):
    db.rpc.return_value.execute.side_effect = [
        SimpleNamespace(data=result)
        for result in results
    ]


def test_eligibility(env):
    client, db = env
    returns(db, {'ok': True, 'can_depart': True})
    r = client.get(
        f'/adventure/v2/departure/{LIFECYCLE}/eligibility'
    )
    assert r.status_code == 200
    assert r.json()['can_depart'] is True
    assert r.headers['cache-control'] == 'no-store'
    db.rpc.assert_called_once_with(
        'get_world_departure_eligibility_v2',
        {'p_user_id': 42, 'p_lifecycle_id': LIFECYCLE},
    )


def test_start(env):
    client, db = env
    returns(db, {
        'ok': True,
        'journey_id': JOURNEY,
        'lifecycle_id': LIFECYCLE,
    }, state_result())

    r = client.post(
        '/adventure/v2/start',
        json={'lifecycle_id': LIFECYCLE},
    )
    assert r.status_code == 200
    assert r.json()['journey_id'] == JOURNEY
    assert db.rpc.call_count == 2


def test_start_rejected(env):
    client, db = env
    returns(db, {
        'ok': False, 'reason': 'insufficient_energy'
    })
    r = client.post(
        '/adventure/v2/start',
        json={'lifecycle_id': LIFECYCLE},
    )
    assert r.status_code == 409
    assert db.rpc.call_count == 1


def test_state_privacy(env):
    client, db = env
    returns(db, state_result())
    r = client.get(BASE + '/state')
    assert r.status_code == 200
    assert 'direction' not in r.json()
    assert 'last_mood_id' not in r.json()
    assert r.headers['cache-control'] == 'no-store'


def test_state_rejected(env):
    client, db = env
    returns(db, {'ok': False})
    assert client.get(BASE + '/state').status_code == 409


def test_state_wrong_identity(env):
    client, db = env
    result = state_result()
    result['journey_id'] = str(uuid4())
    returns(db, result)
    assert client.get(BASE + '/state').status_code == 503


def test_gate_read(env):
    client, db = env
    returns(db, gate_result('pending'))
    r = client.get(GATE)
    assert r.status_code == 200
    assert r.json()['journey_id'] == JOURNEY
    assert db.rpc.call_args.args[1]['p_operation'] == 'read'


def test_gate_locked(env):
    client, db = env
    returns(db, {'error': 'locked'})
    with patch.object(a, 'run_puzzle') as runner:
        assert client.get(GATE + '/puzzle').status_code == 409
        runner.assert_not_called()


def test_gate_wrong_journey(env):
    client, db = env
    result = gate_result()
    result['row']['journey_id'] = str(uuid4())
    returns(db, result)
    assert client.get(GATE).status_code == 503


def test_open(env):
    client, db = env
    returns(db, gate_result())
    with patch.object(a, 'run_puzzle', return_value={'board': []}):
        r = client.post(GATE + '/open?lang=en')
    assert r.status_code == 200
    assert r.json()['puzzle']['lang'] == 'en'
    assert db.rpc.call_args.args[1]['p_operation'] == 'open'


def test_puzzle_read(env):
    client, db = env
    returns(db, gate_result())
    with patch.object(a, 'run_puzzle', return_value={'board': []}):
        r = client.get(GATE + '/puzzle')
    assert r.status_code == 200
    assert db.rpc.call_args.args[1]['p_operation'] == 'read'


@pytest.mark.parametrize('correct', [True, False])
def test_server_verdict(env, correct):
    client, db = env
    returns(
        db,
        gate_result(),
        gate_result('completed' if correct else 'cooldown'),
    )

    with patch.object(
        a, 'run_puzzle', return_value={'correct': correct}
    ) as runner:
        r = client.post(GATE + '/puzzle', json={
            'operation': 'submit',
            'attempt': 1,
            'revision': 0,
            'answer': 'test',
        })

    assert r.status_code == 200
    assert db.rpc.call_args.args[1]['p_correct'] is correct
    assert db.rpc.call_args.args[1]['p_journey_id'] == JOURNEY
    runner.assert_called_once()


def test_client_verdict_rejected(env):
    client, db = env
    r = client.post(GATE + '/puzzle', json={
        'operation': 'submit',
        'attempt': 1,
        'revision': 0,
        'answer': 'test',
        'correct': True,
    })
    assert r.status_code == 422
    db.rpc.assert_not_called()


def test_stale_revision(env):
    client, db = env
    returns(db, gate_result(revision=2))
    with patch.object(a, 'run_puzzle', return_value={'board': []}):
        r = client.post(GATE + '/puzzle', json={
            'operation': 'submit',
            'attempt': 1,
            'revision': 0,
        })
    assert r.status_code == 200
    assert r.json()['conflict'] == 'stale'
    assert db.rpc.call_count == 1


def test_move(env):
    client, db = env
    returns(db, gate_result(), gate_result(revision=1))
    with patch.object(a, 'run_puzzle', return_value={'board': []}):
        r = client.post(GATE + '/puzzle', json={
            'operation': 'move',
            'attempt': 1,
            'revision': 0,
            'move': 'left',
        })
    assert r.status_code == 200
    assert db.rpc.call_args.args[1]['p_move'] == 'left'


def test_invalid_move(env):
    client, db = env
    returns(db, gate_result())
    with patch.object(a, 'run_puzzle', return_value={'invalid': True}):
        r = client.post(GATE + '/puzzle', json={
            'operation': 'move',
            'attempt': 1,
            'revision': 0,
            'move': 'left',
        })
    assert r.status_code == 422
    assert db.rpc.call_count == 1


def test_reset(env):
    client, db = env
    returns(db, gate_result(), gate_result(revision=1))
    with patch.object(a, 'run_puzzle', return_value={'board': []}):
        r = client.post(GATE + '/puzzle', json={
            'operation': 'reset',
            'attempt': 1,
            'revision': 0,
        })
    assert r.status_code == 200
    assert db.rpc.call_args.args[1]['p_operation'] == 'reset'


def test_cooldown_submit_blocked(env):
    client, db = env
    returns(db, gate_result('cooldown'))
    with patch.object(a, 'run_puzzle') as runner:
        r = client.post(GATE + '/puzzle', json={
            'operation': 'submit',
            'attempt': 1,
            'revision': 0,
        })
        runner.assert_not_called()
    assert r.status_code == 200
    assert db.rpc.call_count == 1


def test_depart_gate(env):
    client, db = env
    returns(db, True, state_result())
    r = client.post(BASE + '/depart-gate', json={
        'region': 1, 'gate': 1,
    })
    assert r.status_code == 200
    assert db.rpc.call_count == 2


def test_depart_gate_rejected(env):
    client, db = env
    returns(db, False)
    r = client.post(BASE + '/depart-gate', json={
        'region': 1, 'gate': 1,
    })
    assert r.status_code == 409
    assert db.rpc.call_count == 1


@pytest.mark.parametrize('suffix', [
    '/gates/0/1',
    '/gates/9/1',
    '/gates/1/0',
    '/gates/1/6',
])
def test_invalid_gate(env, suffix):
    client, db = env
    assert client.get(BASE + suffix).status_code == 404
    db.rpc.assert_not_called()


def test_invalid_uuid(env):
    client, db = env
    r = client.get('/adventure/v2/journeys/bad/state')
    assert r.status_code == 422
    db.rpc.assert_not_called()


def test_rpc_failure(env):
    client, db = env
    db.rpc.return_value.execute.side_effect = RuntimeError(
        'private database error'
    )
    r = client.get(BASE + '/state')
    assert r.status_code == 503
    assert 'private database error' not in r.text
    db.table.assert_not_called()

# W02-C5-8D-API TESTS BEGIN

SANCTUARY = str(uuid4())
ARRIVAL_TIME = '2026-12-13T12:00:00+00:00'


def arrival_v2_result(ready=True, decision=None):
    result = {
        'ok': True,
        'journey_id': JOURNEY,
        'region': 1,
        'ready': ready,
        'discovered': ready,
        'destinationKey': 'lighthouse' if ready else None,
        'dueAt': ARRIVAL_TIME if ready else None,
        'decision': decision,
        'private_data': 'must not leak',
    }

    if ready:
        result.update({
            'lifecycle_id': LIFECYCLE,
            'replayed': decision == 'settled',
        })

    return result


def settlement_v2_result(replayed=False):
    result = {
        'ok': True,
        'journey_id': JOURNEY,
        'lifecycle_id': LIFECYCLE,
        'sanctuary_id': SANCTUARY,
        'destination_key': 'lighthouse',
        'settled_at': ARRIVAL_TIME,
        'replayed': replayed,
        'private_data': 'must not leak',
    }

    if not replayed:
        result['new_sanctuary'] = True

    return result


@pytest.mark.parametrize('ready', [True, False])
def test_v2_arrival_read(env, ready):
    client, db = env
    returns(db, arrival_v2_result(ready))

    r = client.get(BASE + '/arrival')

    assert r.status_code == 200
    assert r.json()['ready'] is ready
    assert r.json()['discovered'] is ready
    assert r.headers['cache-control'] == 'no-store'
    assert 'private_data' not in r.json()

    db.rpc.assert_called_once_with(
        'world_journey_arrival_v2',
        {
            'p_user_id': 42,
            'p_journey_id': JOURNEY,
        },
    )

    db.table.assert_not_called()


def test_v2_historical_arrival(env):
    client, db = env
    returns(db, arrival_v2_result(True, 'settled'))

    r = client.get(BASE + '/arrival')

    assert r.status_code == 200
    assert r.json()['decision'] == 'settled'
    assert r.json()['replayed'] is True


@pytest.mark.parametrize('replayed', [False, True])
def test_v2_settlement_success(env, replayed):
    client, db = env
    returns(db, settlement_v2_result(replayed))

    r = client.post(BASE + '/settle')

    assert r.status_code == 200
    assert r.json()['sanctuary_id'] == SANCTUARY
    assert r.json()['lifecycle_id'] == LIFECYCLE
    assert r.json()['replayed'] is replayed
    assert r.json()['new_sanctuary'] is (not replayed)
    assert r.headers['cache-control'] == 'no-store'
    assert 'private_data' not in r.json()

    db.rpc.assert_called_once_with(
        'settle_world_companion_v2',
        {
            'p_user_id': 42,
            'p_journey_id': JOURNEY,
        },
    )

    db.table.assert_not_called()


def test_v2_existing_sanctuary(env):
    client, db = env
    result = settlement_v2_result()
    result['new_sanctuary'] = False
    returns(db, result)

    r = client.post(BASE + '/settle', json={})

    assert r.status_code == 200
    assert r.json()['new_sanctuary'] is False


def test_v2_settlement_retry(env):
    client, db = env

    returns(
        db,
        settlement_v2_result(),
        settlement_v2_result(True),
    )

    first = client.post(BASE + '/settle')
    second = client.post(BASE + '/settle')

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()['replayed'] is False
    assert second.json()['replayed'] is True

    for key in (
        'journey_id',
        'lifecycle_id',
        'sanctuary_id',
        'settled_at',
    ):
        assert first.json()[key] == second.json()[key]

    assert db.rpc.call_count == 2


@pytest.mark.parametrize('reason', [
    'disabled',
    'arrival_not_ready',
    'journey_incomplete',
    'inactive_lifecycle',
    'invalid_companion',
    'companion_already_resident',
])
def test_v2_settlement_rejected(env, reason):
    client, db = env
    returns(db, {'ok': False, 'reason': reason})

    r = client.post(BASE + '/settle')

    assert r.status_code == 409
    assert r.json()['detail']['reason'] == reason
    assert db.rpc.call_count == 1


@pytest.mark.parametrize('method,suffix', [
    ('GET', '/arrival'),
    ('POST', '/settle'),
])
def test_v2_arrival_account_isolation(env, method, suffix):
    client, db = env

    returns(db, {
        'ok': False,
        'reason': 'journey_unavailable',
    })

    r = client.request(method, BASE + suffix)

    assert r.status_code == 404
    assert db.rpc.call_args.args[1]['p_user_id'] == 42
    assert db.rpc.call_count == 1


@pytest.mark.parametrize('field,value', [
    ('journey_id', str(uuid4())),
    ('region', 0),
    ('region', True),
    ('ready', 'true'),
    ('discovered', False),
    ('destinationKey', None),
    ('dueAt', 'invalid'),
    ('decision', 'continued'),
    ('lifecycle_id', 'invalid'),
    ('replayed', 1),
])
def test_v2_invalid_arrival_response(env, field, value):
    client, db = env
    result = arrival_v2_result()
    result[field] = value
    returns(db, result)

    assert client.get(BASE + '/arrival').status_code == 503


@pytest.mark.parametrize('field,value', [
    ('journey_id', str(uuid4())),
    ('lifecycle_id', 'invalid'),
    ('sanctuary_id', None),
    ('destination_key', ''),
    ('settled_at', 'invalid'),
    ('replayed', 'false'),
    ('new_sanctuary', None),
])
def test_v2_invalid_settlement_response(env, field, value):
    client, db = env
    result = settlement_v2_result()
    result[field] = value
    returns(db, result)

    assert client.post(BASE + '/settle').status_code == 503


@pytest.mark.parametrize('method,suffix', [
    ('GET', '/arrival'),
    ('POST', '/settle'),
])
def test_v2_arrival_invalid_uuid(env, method, suffix):
    client, db = env

    r = client.request(
        method,
        '/adventure/v2/journeys/invalid' + suffix,
    )

    assert r.status_code == 422
    db.rpc.assert_not_called()


@pytest.mark.parametrize('body', [
    {'user_id': 999},
    {'journey_id': str(uuid4())},
    {'lifecycle_id': str(uuid4())},
    {'sanctuary_id': str(uuid4())},
    {'destination_key': 'airplane'},
    {'action': 'continue'},
])
def test_v2_settlement_client_override_blocked(env, body):
    client, db = env

    r = client.post(BASE + '/settle', json=body)

    assert r.status_code == 422
    db.rpc.assert_not_called()


@pytest.mark.parametrize('method,suffix', [
    ('GET', '/arrival'),
    ('POST', '/settle'),
])
def test_v2_arrival_rpc_failure(env, method, suffix):
    client, db = env

    db.rpc.return_value.execute.side_effect = RuntimeError(
        'private database failure'
    )

    r = client.request(method, BASE + suffix)

    assert r.status_code == 503
    assert 'private database failure' not in r.text
    db.table.assert_not_called()


@pytest.mark.parametrize('method,suffix', [
    ('GET', '/arrival'),
    ('POST', '/settle'),
])
def test_v2_arrival_unknown_reason_hidden(env, method, suffix):
    client, db = env

    returns(db, {
        'ok': False,
        'reason': 'private internal failure',
    })

    r = client.request(method, BASE + suffix)

    assert r.status_code == 503
    assert 'private internal failure' not in r.text


@pytest.mark.parametrize('method,suffix', [
    ('GET', '/arrival'),
    ('POST', '/settle'),
])
def test_v2_arrival_auth_dependency(env, method, suffix):
    client, db = env

    def reject():
        raise a.HTTPException(
            status_code=401,
            detail='Authentication required',
        )

    client.app.dependency_overrides[
        a.get_current_user
    ] = reject

    r = client.request(method, BASE + suffix)

    assert r.status_code == 401
    db.rpc.assert_not_called()


@pytest.mark.parametrize('value', [
    None, True, 0, -1, 'invalid'
])
def test_v2_arrival_invalid_account(env, value):
    client, db = env

    client.app.dependency_overrides[
        a.get_current_user
    ] = lambda: {'user_id': value}

    r = client.post(BASE + '/settle')

    assert r.status_code == 401
    db.rpc.assert_not_called()


@pytest.mark.parametrize('result', [
    None, [], {}, {'ok': 'true'}
])
def test_v2_settlement_malformed_rpc(env, result):
    client, db = env
    returns(db, result)

    assert client.post(BASE + '/settle').status_code == 503


def test_v2_arrival_missing_field(env):
    client, db = env
    result = arrival_v2_result()
    del result['dueAt']
    returns(db, result)

    assert client.get(BASE + '/arrival').status_code == 503


def test_v2_arrival_disabled(env):
    client, db = env

    returns(db, {
        'ok': False,
        'reason': 'disabled',
    })

    assert client.get(BASE + '/arrival').status_code == 409


def test_v2_arrival_pending_due_at(env):
    client, db = env

    result = arrival_v2_result(False)
    result['dueAt'] = ARRIVAL_TIME
    returns(db, result)

    r = client.get(BASE + '/arrival')

    assert r.status_code == 200
    assert r.json()['ready'] is False
    assert r.json()['dueAt'] == ARRIVAL_TIME


def test_v2_pending_arrival_cannot_expose_destination(env):
    client, db = env

    result = arrival_v2_result(False)
    result['destinationKey'] = 'lighthouse'
    returns(db, result)

    assert client.get(BASE + '/arrival').status_code == 503

# W02-C5-8D-API TESTS END


# W09-04C-3B: V2 limits must follow the journey snapshot.
@pytest.mark.parametrize('seconds', [360, 480, 720])
def test_v2_snapshot_gate_limit(env, seconds):
    client, db = env
    result = gate_result('pending')
    result['row'] = None
    result['limitSeconds'] = seconds
    returns(db, result)
    response = client.get(GATE)
    assert response.status_code == 200
    assert response.json()['limitSeconds'] == seconds


@pytest.mark.parametrize('value', [None, False, True, 0, -60, 360.0, '360'])
def test_v2_invalid_snapshot_gate_limit(env, value):
    client, db = env
    result = gate_result()
    result['limitSeconds'] = value
    returns(db, result)
    response = client.get(GATE)
    assert response.status_code == 503


def test_v2_missing_snapshot_gate_limit(env):
    client, db = env
    result = gate_result()
    del result['limitSeconds']
    returns(db, result)
    assert client.get(GATE).status_code == 503


def test_v2_open_snapshot_gate_limit(env):
    client, db = env
    returns(db, gate_result())
    with patch.object(a, 'run_puzzle', return_value={'board': []}):
        response = client.post(GATE + '/open')
    assert response.status_code == 200
    assert response.json()['limitSeconds'] == 360


def test_legacy_gate_limit_unchanged():
    result = gate_result('pending')
    del result['limitSeconds']
    assert a.gate_response(result, 1, 1)['limitSeconds'] == 300
