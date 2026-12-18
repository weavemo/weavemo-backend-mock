# routers/adventure.py
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from fastapi import APIRouter, Depends, HTTPException
from db.database import get_supabase
from dependencies.auth import get_current_user
from services.adventure_engine import settle_daily, utc_now, parse_time
from services.adventure_puzzle import run_puzzle

router = APIRouter()
GATE_MINUTES = (5, 8, 10, 15, 20)


def latest_mood(db, user_id):
    response = (db.table('moods').select('id,main_valence,energy,recorded_at')
                .eq('user_id', user_id).order('recorded_at', desc=True)
                .order('id', desc=True).limit(1).execute())
    return response.data[0] if response.data else None


def current_journey(db, user_id):
    response = (db.table('adventure_journeys').select('*').eq('user_id', user_id)
                .limit(1).execute())
    return response.data[0] if response.data else None


def direction_for(valence):
    # Keep the emotional direction mapping private.
    return {-2: 'west', -1: 'south', 0: 'north', 1: 'east', 2: 'northeast'}[int(valence)]




def settle_journey(db, user_id, now=None):
    """Settle complete travel days without resetting the departure clock."""
    now = parse_time(now or utc_now())

    for _ in range(3):
        row = current_journey(db, user_id)
        if not row:
            return None

        region = int(row['region'])

        progress = (
            db.table('adventure_puzzle_progress')
            .select('gate,status,verified_at')
            .eq('user_id', user_id)
            .eq('region', region)
            .execute()
        ).data or []

        done = {
            int(item['gate']) for item in progress
            if item['status'] == 'completed' and item['verified_at']
        }

        next_gate = next(
            (gate for gate in range(1, 6) if gate not in done),
            None
        )

        permission = (
            db.table('adventure_travel_permissions')
            .select('allowed_distance')
            .eq('user_id', user_id)
            .eq('region', region)
            .limit(1)
            .execute()
        ).data or []

        allowed = float(permission[0]['allowed_distance']) if permission else 3.0
        ceiling = min(float(next_gate * 3 if next_gate else 18), allowed)

        distance = float(row['distance'])
        original_cursor = row.get('travel_cursor_at')

        cursor = parse_time(
            original_cursor or row['updated_at']
        )

        energy = row['energy']
        last_mood_id = row['last_mood_id']

        if cursor > now:
            return row

        if distance < ceiling:
            changes = (
                db.table('moods')
                .select('id,energy,recorded_at')
                .eq('user_id', user_id)
                .gt('recorded_at', cursor.isoformat())
                .lte('recorded_at', now.isoformat())
                .order('recorded_at')
                .order('id')
                .execute()
            ).data or []

            distance, energy, last_mood_id, cursor = settle_daily(
                distance, energy, last_mood_id,
                cursor, now, ceiling, changes
            )

        if distance >= ceiling:
            mood = latest_mood(db, user_id)
            if mood:
                energy = mood['energy']
                last_mood_id = mood['id']

        if (
            original_cursor
            and parse_time(original_cursor) == cursor
            and abs(distance - float(row['distance'])) < 1e-9
            and str(energy) == str(row['energy'])
            and str(last_mood_id) == str(row['last_mood_id'])
        ):
            return row

        updated = (
            db.table('adventure_journeys')
            .update({
                'distance': distance,
                'energy': energy,
                'last_mood_id': last_mood_id,
                'travel_cursor_at': cursor.isoformat(),
                'updated_at': now.isoformat(),
            })
            .eq('user_id', user_id)
            .eq('region', region)
            .eq('updated_at', row['updated_at'])
            .execute()
        )

        if updated.data:
            return updated.data[0]

    return current_journey(db, user_id)


def journey_public_state(db, user_id, now=None):
    now = now or utc_now()
    row = settle_journey(db, user_id, now)
    if not row:
        return None
    distance = min(18.0, float(row['distance']))
    completed = (db.table('adventure_puzzle_progress').select('region,gate')
                 .eq('user_id', user_id).eq('status', 'completed')
                 .not_.is_('verified_at', 'null').execute()).data or []
    gate_at_checkpoint = min(5, max(1, int(distance // 3)))
    permission = (db.table('adventure_travel_permissions').select('allowed_distance')
                  .eq('user_id', user_id).eq('region', row['region']).limit(1).execute()).data
    allowed = float(permission[0]['allowed_distance']) if permission else 3.0
    departure_required = (distance < 18 and allowed <= gate_at_checkpoint * 3 and
                          (row['region'] - 1) * 5 + gate_at_checkpoint - 1 in
                          {(p['region'] - 1) * 5 + p['gate'] - 1 for p in completed})
    arrival = db.rpc('adventure_arrival_v1', {'p_user_id': user_id, 'p_action': 'read'}).execute().data
    return {'arrival': arrival, 'departureRequired': departure_required, 'region': row['region'], 'distance': distance,
            'progress': round(distance / 18.0, 6), 'arrived': bool(arrival and arrival.get('ready')), 
            'startedAt': row['started_at'],
            'completedGates': sorted((p['region'] - 1) * 5 + p['gate'] - 1 for p in completed)}

@router.post('/start')
def start_journey(db=Depends(get_supabase), user=Depends(get_current_user)):
    user_id = int(user['user_id'])
    existing = current_journey(db, user_id)
    if existing:
        return journey_public_state(db, user_id)
    mood = latest_mood(db, user_id)
    if not mood:
        raise HTTPException(status_code=409, detail='Mood check-in required before departure')
    now = utc_now().isoformat()
    row = {'user_id': user_id, 'region': 1, 'distance': 0,
           'direction': direction_for(mood['main_valence']),
           'energy': mood['energy'], 'last_mood_id': mood['id'],
           'started_at': now, 'updated_at': now}
    # SQL checks energy/readiness and creates the journey under the SAME user lock.
    result = db.rpc('depart_companion_v1', {'p_user_id': user_id, 'p_journey': row}).execute().data
    if not isinstance(result, dict) or result.get('ok') is not True:
        raise HTTPException(status_code=409, detail='Companion is not ready for departure')
    stored = current_journey(db, user_id)
    if not stored:
        raise HTTPException(status_code=503, detail='Journey could not be loaded')
    return journey_public_state(db, user_id)


@router.get('/state')
def get_journey_state(db=Depends(get_supabase), user=Depends(get_current_user)):
    return journey_public_state(db, int(user['user_id']))


Language = Literal['ko', 'en']
ActionCode = Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=r'^[\w-]+$')]


class PuzzleAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    operation: Literal['move', 'reset', 'submit']
    attempt: int = Field(ge=1, strict=True)
    revision: int = Field(ge=0, strict=True)
    move: ActionCode | None = None
    answer: str = Field(default='', max_length=80)


class RegionAdvance(BaseModel):
    region: int = Field(ge=1, le=7)


def gate_rpc(db, user_id, region, gate, operation, **parameters):
    if not (1 <= region <= 8 and 1 <= gate <= 5):
        raise HTTPException(status_code=404, detail='Unknown gate')
    return db.rpc('adventure_gate_v1', {
        'p_user_id': user_id, 'p_region': region, 'p_gate': gate,
        'p_operation': operation, **parameters,
    }).execute().data


def gate_response(result, region, gate, lang=None, board=None):
    if result['error'] == 'locked':
        raise HTTPException(status_code=409, detail='Gate is locked')
    row = result['row'] or {}
    status = 'retry_ready' if result['retryReady'] else row.get('status', 'pending')
    response = {
        'region': region, 'gate': gate, 'status': status,
        'limitSeconds': GATE_MINUTES[gate - 1] * 60,
        'deadlineAt': row.get('deadline_at') if status == 'playing' else None,
        'cooldownUntil': row.get('cooldown_until') if status == 'cooldown' else None,
        'completedAt': row.get('completed_at'),
        'attemptCount': row.get('attempt_count', 0),
        'revision': row.get('revision', 0),
        'serverNow': result['now'],
        'conflict': result['error'],
    }
    if lang and status == 'playing':
        payload = board if board is not None else run_puzzle(row, 'read', lang)
        response['puzzle'] = {**payload, 'lang': lang}
    return response


@router.get('/gates/{region}/{gate}')
def get_gate(region: int, gate: int, db=Depends(get_supabase), user=Depends(get_current_user)):
    result = gate_rpc(db, int(user['user_id']), region, gate, 'read')
    return gate_response(result, region, gate)


@router.get('/gates/{region}/{gate}/puzzle')
def get_puzzle(region: int, gate: int, lang: Language = 'ko',
               db=Depends(get_supabase), user=Depends(get_current_user)):
    result = gate_rpc(db, int(user['user_id']), region, gate, 'read')
    return gate_response(result, region, gate, lang)


@router.post('/gates/{region}/{gate}/open')
def open_gate(region: int, gate: int, lang: Language = 'ko',
              db=Depends(get_supabase), user=Depends(get_current_user)):
    user_id = int(user['user_id'])
    if not (1 <= region <= 8 and 1 <= gate <= 5):
        raise HTTPException(status_code=404, detail='Unknown gate')
    settle_journey(db, user_id)
    result = gate_rpc(db, user_id, region, gate, 'open')
    return gate_response(result, region, gate, lang)


@router.post('/gates/{region}/{gate}/puzzle')
def play_puzzle(region: int, gate: int, body: PuzzleAction, lang: Language = 'ko',
                db=Depends(get_supabase), user=Depends(get_current_user)):
    user_id = int(user['user_id'])
    current = gate_rpc(db, user_id, region, gate, 'read')
    row = current['row']
    if not row or row['status'] != 'playing':
        return gate_response(current, region, gate, lang)
    if (row['attempt_count'], row['revision']) != (body.attempt, body.revision):
        current['error'] = 'stale'
        return gate_response(current, region, gate, lang)
    board = None
    parameters = {'p_attempt': body.attempt, 'p_revision': body.revision}
    if body.operation == 'move':
        if not body.move:
            raise HTTPException(status_code=422, detail='Puzzle action is required')
        if len(row['moves']) < 256:
            board = run_puzzle(row, 'move', lang, move=body.move)
            if board.get('invalid'):
                raise HTTPException(status_code=422, detail='Invalid puzzle action')
        parameters['p_move'] = body.move
    elif body.operation == 'submit':
        parameters['p_correct'] = run_puzzle(row, 'submit', lang, answer=body.answer)['correct']
        if parameters['p_correct']:
            settle_journey(db, user_id)
    result = gate_rpc(db, user_id, region, gate, body.operation, **parameters)
    return gate_response(result, region, gate, lang, board if result['changed'] else None)



class GateDeparture(BaseModel):
    region: int = Field(ge=1, le=8)
    gate: int = Field(ge=1, le=5)


@router.post('/depart-gate')
def depart_gate(body: GateDeparture, db=Depends(get_supabase), user=Depends(get_current_user)):
    user_id = int(user['user_id'])
    # SQL verifies the gate completion and performs an atomic, monotonic unlock.
    ok = db.rpc('adventure_depart_gate_v1', {
        'p_user_id': user_id, 'p_region': body.region, 'p_gate': body.gate,
    }).execute().data
    if not ok:
        raise HTTPException(status_code=409, detail='Gate is not completed or departure is unavailable')
    return journey_public_state(db, user_id)

@router.post('/next-region')
def next_region(body: RegionAdvance, db=Depends(get_supabase), user=Depends(get_current_user)):
    # One journey ends at its own destination; never advance to another region.
    raise HTTPException(status_code=409, detail='Journey ends at its destination; next-region is disabled')


class ArrivalChoice(BaseModel):
    action: Literal['settle', 'continue']


@router.post('/arrival/choice')
def arrival_choice(body: ArrivalChoice, db=Depends(get_supabase), user=Depends(get_current_user)):
    user_id = int(user['user_id'])
    try:
        result = db.rpc('adventure_arrival_decide_v1', {
            'p_user_id': user_id, 'p_action': body.action,
        }).execute().data
    except Exception as exc:
        # Avoid leaking database internals to the client.
        raise HTTPException(status_code=409, detail='Arrival action unavailable') from exc
    if result is None:
        raise HTTPException(status_code=409, detail='Five verified gates required')
    return journey_public_state(db, user_id)


# W02-C5-8C-PUZZLE-API BEGIN

from uuid import UUID
from fastapi import Response


class WorldDepartureV2(BaseModel):
    model_config = ConfigDict(extra='forbid')
    lifecycle_id: UUID


class WorldGateDepartureV2(BaseModel):
    model_config = ConfigDict(extra='forbid')
    region: int = Field(ge=1, le=8, strict=True)
    gate: int = Field(ge=1, le=5, strict=True)


def _journey_v2_user(user):
    try:
        value = user['user_id']
        if isinstance(value, bool):
            raise ValueError()
        user_id = int(value)
        if not 0 < user_id <= 9223372036854775807:
            raise ValueError()
        return user_id
    except (KeyError, TypeError, ValueError, OverflowError):
        raise HTTPException(
            status_code=401, detail='Invalid account'
        ) from None


def _journey_v2_rpc(db, name, parameters):
    try:
        return db.rpc(name, parameters).execute().data
    except Exception:
        raise HTTPException(
            status_code=503,
            detail='Journey service unavailable',
        ) from None


def _journey_v2_state(db, user_id, journey_id):
    result = _journey_v2_rpc(
        db, 'settle_world_journey_v2', {
            'p_user_id': user_id,
            'p_journey_id': str(journey_id),
        }
    )

    if not isinstance(result, dict):
        raise HTTPException(
            status_code=503, detail='Invalid journey response'
        )

    if result.get('ok') is not True:
        raise HTTPException(
            status_code=409, detail='Journey unavailable'
        )

    if result.get('journey_id') != str(journey_id):
        raise HTTPException(
            status_code=503, detail='Invalid journey identity'
        )

    fields = (
        'journey_id', 'lifecycle_id', 'region',
        'distance', 'progress', 'startedAt',
        'completedGates', 'departureRequired',
        'destinationReached', 'serverNow',
    )

    if any(field not in result for field in fields):
        raise HTTPException(
            status_code=503, detail='Incomplete journey state'
        )

    return {field: result[field] for field in fields}


def _journey_v2_gate_rpc(
    db, user_id, journey_id,
    region, gate, operation, **parameters
):
    if not (1 <= region <= 8 and 1 <= gate <= 5):
        raise HTTPException(
            status_code=404, detail='Unknown gate'
        )

    result = _journey_v2_rpc(
        db, 'world_journey_gate_v2', {
            'p_user_id': user_id,
            'p_journey_id': str(journey_id),
            'p_region': region,
            'p_gate': gate,
            'p_operation': operation,
            **parameters,
        }
    )

    if not isinstance(result, dict):
        raise HTTPException(
            status_code=503, detail='Invalid gate response'
        )

    if result.get('error') == 'locked':
        raise HTTPException(
            status_code=409, detail='Gate is locked'
        )

    required = (
        'error', 'row', 'retryReady', 'now', 'changed',
        'limitSeconds',
    )

    if any(key not in result for key in required):
        raise HTTPException(
            status_code=503, detail='Incomplete gate response'
        )

    # V2 uses its immutable journey snapshot, not the legacy GATE_MINUTES.
    limit_seconds = result['limitSeconds']
    if type(limit_seconds) is not int or limit_seconds <= 0:
        raise HTTPException(
            status_code=503, detail='Invalid gate time limit'
        )

    row = result['row']

    if row is not None:
        if (
            not isinstance(row, dict)
            or row.get('journey_id') != str(journey_id)
            or row.get('region') != region
            or row.get('gate') != gate
        ):
            raise HTTPException(
                status_code=503, detail='Invalid gate identity'
            )

    return result


def _journey_v2_gate_response(
    result, journey_id, region, gate, lang=None
):
    response = gate_response(
        result, region, gate, lang
    )
    response['journey_id'] = str(journey_id)
    response['limitSeconds'] = result['limitSeconds']
    return response


@router.get('/v2/departure/{lifecycle_id}/eligibility')
def world_departure_eligibility_v2(
    lifecycle_id: UUID,
    response: Response,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'

    result = _journey_v2_rpc(
        db, 'get_world_departure_eligibility_v2', {
            'p_user_id': _journey_v2_user(user),
            'p_lifecycle_id': str(lifecycle_id),
        }
    )

    if not isinstance(result, dict):
        raise HTTPException(
            status_code=503, detail='Invalid eligibility response'
        )

    fields = (
        'ok', 'can_depart', 'reason', 'lifecycle_id',
        'journey_mode', 'growth_phase', 'energy',
        'required_energy', 'ready_at', 'server_now',
    )

    return {
        field: result[field]
        for field in fields if field in result
    }


@router.post('/v2/start')
def world_start_journey_v2(
    body: WorldDepartureV2,
    response: Response,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'
    user_id = _journey_v2_user(user)

    result = _journey_v2_rpc(
        db, 'depart_world_companion_v2', {
            'p_user_id': user_id,
            'p_lifecycle_id': str(body.lifecycle_id),
        }
    )

    if not isinstance(result, dict):
        raise HTTPException(
            status_code=503, detail='Invalid departure response'
        )

    if result.get('ok') is not True:
        raise HTTPException(
            status_code=409,
            detail={
                'reason': result.get(
                    'reason', 'departure_unavailable'
                )
            },
        )

    try:
        journey_id = UUID(result['journey_id'])
        if result.get('lifecycle_id') != str(body.lifecycle_id):
            raise ValueError()
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(
            status_code=503, detail='Invalid departure identity'
        ) from None

    return _journey_v2_state(db, user_id, journey_id)


@router.get('/v2/journeys/{journey_id}/state')
def world_journey_state_v2(
    journey_id: UUID,
    response: Response,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'

    return _journey_v2_state(
        db, _journey_v2_user(user), journey_id
    )


@router.get('/v2/journeys/{journey_id}/gates/{region}/{gate}')
def world_get_gate_v2(
    journey_id: UUID,
    region: int,
    gate: int,
    response: Response,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'

    result = _journey_v2_gate_rpc(
        db, _journey_v2_user(user), journey_id,
        region, gate, 'read'
    )

    return _journey_v2_gate_response(
        result, journey_id, region, gate
    )


@router.get('/v2/journeys/{journey_id}/gates/{region}/{gate}/puzzle')
def world_get_puzzle_v2(
    journey_id: UUID,
    region: int,
    gate: int,
    response: Response,
    lang: Language = 'ko',
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'

    result = _journey_v2_gate_rpc(
        db, _journey_v2_user(user), journey_id,
        region, gate, 'read'
    )

    return _journey_v2_gate_response(
        result, journey_id, region, gate, lang
    )


@router.post('/v2/journeys/{journey_id}/gates/{region}/{gate}/open')
def world_open_gate_v2(
    journey_id: UUID,
    region: int,
    gate: int,
    response: Response,
    lang: Language = 'ko',
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'

    result = _journey_v2_gate_rpc(
        db, _journey_v2_user(user), journey_id,
        region, gate, 'open'
    )

    return _journey_v2_gate_response(
        result, journey_id, region, gate, lang
    )


@router.post('/v2/journeys/{journey_id}/gates/{region}/{gate}/puzzle')
def world_play_puzzle_v2(
    journey_id: UUID,
    region: int,
    gate: int,
    body: PuzzleAction,
    response: Response,
    lang: Language = 'ko',
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'
    user_id = _journey_v2_user(user)

    current = _journey_v2_gate_rpc(
        db, user_id, journey_id,
        region, gate, 'read'
    )

    row = current['row']

    if not row or row['status'] != 'playing':
        return _journey_v2_gate_response(
            current, journey_id, region, gate, lang
        )

    if (
        row['attempt_count'], row['revision']
    ) != (body.attempt, body.revision):
        current['error'] = 'stale'

        return _journey_v2_gate_response(
            current, journey_id, region, gate, lang
        )

    parameters = {
        'p_attempt': body.attempt,
        'p_revision': body.revision,
    }

    if body.operation == 'move':
        if not body.move:
            raise HTTPException(
                status_code=422,
                detail='Puzzle action is required',
            )

        if len(row['moves']) < 256:
            board = run_puzzle(
                row, 'move', lang, move=body.move
            )

            if board.get('invalid'):
                raise HTTPException(
                    status_code=422,
                    detail='Invalid puzzle action',
                )

        parameters['p_move'] = body.move

    elif body.operation == 'submit':
        # The client cannot supply the correctness result.
        verdict = run_puzzle(
            row, 'submit', lang, answer=body.answer
        ).get('correct')

        if type(verdict) is not bool:
            raise HTTPException(
                status_code=503,
                detail='Puzzle verification unavailable',
            )

        parameters['p_correct'] = verdict

    result = _journey_v2_gate_rpc(
        db, user_id, journey_id,
        region, gate, body.operation, **parameters
    )

    # Rebuild the board from the committed server row.
    return _journey_v2_gate_response(
        result, journey_id, region, gate, lang
    )


@router.post('/v2/journeys/{journey_id}/depart-gate')
def world_depart_gate_v2(
    journey_id: UUID,
    body: WorldGateDepartureV2,
    response: Response,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'
    user_id = _journey_v2_user(user)

    result = _journey_v2_rpc(
        db, 'depart_world_gate_v2', {
            'p_user_id': user_id,
            'p_journey_id': str(journey_id),
            'p_region': body.region,
            'p_gate': body.gate,
        }
    )

    if result is not True:
        raise HTTPException(
            status_code=409,
            detail='Gate departure unavailable',
        )

    return _journey_v2_state(
        db, user_id, journey_id
    )

# W02-C5-8C-PUZZLE-API END

# W02-C5-8D-API BEGIN

from datetime import datetime


def _arrival_v2_invalid():
    raise HTTPException(
        status_code=503,
        detail='Invalid arrival or settlement response',
    )


def _arrival_v2_uuid(value):
    try:
        return (
            isinstance(value, str)
            and str(UUID(value)) == value
        )
    except (TypeError, ValueError, AttributeError):
        return False


def _arrival_v2_timestamp(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(
            value.replace('Z', '+00:00')
        )
        return parsed.utcoffset() is not None
    except (TypeError, ValueError, OverflowError):
        return False


def _arrival_v2_destination(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 128
        and value == value.strip()
    )


def _arrival_v2_rpc(db, user, journey_id, name):
    result = _journey_v2_rpc(
        db, name, {
            'p_user_id': _journey_v2_user(user),
            'p_journey_id': str(journey_id),
        }
    )

    if not isinstance(result, dict):
        _arrival_v2_invalid()

    if result.get('ok') is False:
        reason = result.get('reason')

        if reason == 'journey_unavailable':
            raise HTTPException(
                status_code=404,
                detail='Journey unavailable',
            )

        if reason in (
            'disabled',
            'arrival_not_ready',
            'journey_incomplete',
            'inactive_lifecycle',
            'invalid_companion',
            'companion_already_resident',
        ):
            raise HTTPException(
                status_code=409,
                detail={'reason': reason},
            )

        raise HTTPException(
            status_code=503,
            detail='Arrival or settlement unavailable',
        )

    if (
        result.get('ok') is not True
        or result.get('journey_id') != str(journey_id)
    ):
        _arrival_v2_invalid()

    return result


@router.get('/v2/journeys/{journey_id}/arrival')
def world_journey_arrival_v2(
    journey_id: UUID,
    response: Response,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'

    result = _arrival_v2_rpc(
        db, user, journey_id,
        'world_journey_arrival_v2',
    )

    required = (
        'region', 'ready', 'discovered',
        'destinationKey', 'dueAt', 'decision',
    )

    if any(key not in result for key in required):
        _arrival_v2_invalid()

    region = result['region']
    ready = result['ready']
    discovered = result['discovered']
    destination = result['destinationKey']
    due_at = result['dueAt']
    decision = result['decision']

    if (
        type(region) is not int
        or not 1 <= region <= 8
        or type(ready) is not bool
        or type(discovered) is not bool
        or ready != discovered
    ):
        _arrival_v2_invalid()

    if ready:
        if (
            not _arrival_v2_uuid(
                result.get('lifecycle_id')
            )
            or not _arrival_v2_destination(destination)
            or not _arrival_v2_timestamp(due_at)
            or decision not in (None, 'settled')
            or type(result.get('replayed')) is not bool
        ):
            _arrival_v2_invalid()

    else:
        if (
            destination is not None
            or decision is not None
            or (
                due_at is not None
                and not _arrival_v2_timestamp(due_at)
            )
        ):
            _arrival_v2_invalid()

    return {
        'ok': True,
        'journey_id': str(journey_id),
        'lifecycle_id': (
            result['lifecycle_id'] if ready else None
        ),
        'region': region,
        'ready': ready,
        'discovered': discovered,
        'destinationKey': destination,
        'dueAt': due_at,
        'decision': decision,
        'replayed': (
            result['replayed'] if ready else False
        ),
    }


class WorldSettlementV2(BaseModel):
    model_config = ConfigDict(extra='forbid')


@router.post('/v2/journeys/{journey_id}/settle')
def world_settle_companion_v2(
    journey_id: UUID,
    response: Response,
    body: WorldSettlementV2 | None = None,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers['Cache-Control'] = 'no-store'

    result = _arrival_v2_rpc(
        db, user, journey_id,
        'settle_world_companion_v2',
    )

    replayed = result.get('replayed')

    if (
        type(replayed) is not bool
        or not _arrival_v2_uuid(
            result.get('lifecycle_id')
        )
        or not _arrival_v2_uuid(
            result.get('sanctuary_id')
        )
        or not _arrival_v2_destination(
            result.get('destination_key')
        )
        or not _arrival_v2_timestamp(
            result.get('settled_at')
        )
    ):
        _arrival_v2_invalid()

    if (
        not replayed
        and type(result.get('new_sanctuary')) is not bool
    ):
        _arrival_v2_invalid()

    return {
        'ok': True,
        'replayed': replayed,
        'journey_id': str(journey_id),
        'lifecycle_id': result['lifecycle_id'],
        'sanctuary_id': result['sanctuary_id'],
        'destination_key': result['destination_key'],
        'settled_at': result['settled_at'],
        'new_sanctuary': (
            False if replayed
            else result['new_sanctuary']
        ),
    }

# W02-C5-8D-API END
