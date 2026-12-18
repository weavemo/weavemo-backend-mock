# routers/admin_reference_defaults.py
"""Admin-only independent default storage; never a live-settings publication."""
import json
from typing import Any, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from db.database import get_supabase
from dependencies.admin import require_admin
from routers.world_restoration import identity, rpc, HEADERS

router = APIRouter(prefix='/defaults')

ReferenceSection = Literal[
    'egg', 'exchange', 'growth', 'difficulty', 'mystery', 'xp', 'journey',
    'care_prices', 'simulation_scenario',
]

class ReferenceSave(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    section: ReferenceSection
    expected_revision: int = Field(ge=1, le=2147483646)
    value: dict[str, Any] | list[dict[str, Any]]

    @model_validator(mode='after')
    def check_shape_and_size(self):
        if not self.value or (self.section=='care_prices') != isinstance(self.value, list):
            raise ValueError('wrong reference default shape')
        # The database is the authoritative field-level validator. Reject
        # unserializable/nonfinite and overly large values before any RPC.
        try:
            raw = json.dumps(self.value, ensure_ascii=False, allow_nan=False)
            size = len(raw.encode('utf-8'))
        except (TypeError, ValueError, OverflowError, RecursionError) as exc:
            raise ValueError('invalid reference default JSON') from exc
        if size > 262144:
            raise ValueError('reference default too large')
        return self

def _call(db, user, name, args):
    # Only the authenticated server-side identity supplies p_admin_id.
    result = rpc(db, name, {'p_admin_id': identity(user), **args})
    if not isinstance(result, dict):
        raise HTTPException(502, {'reason':'invalid_reference_response'}, headers=HEADERS)
    if result.get('ok') is not True:
        reason = result.get('reason')
        status = {
            'admin_required':403, 'invalid_default':422, 'invalid_request':422,
            'version_conflict':409, 'default_unconfigured':404,
        }.get(reason, 502) if isinstance(reason, str) else 502
        detail = {'reason': reason if status!=502 else 'reference_request_failed'}
        revision = result.get('current_revision')
        if status==409 and type(revision) is int and revision>0:
            detail['current_revision'] = revision
        raise HTTPException(status, detail, headers=HEADERS)
    if result.get('live_write') is not False:
        raise HTTPException(502, {'reason':'invalid_reference_response'}, headers=HEADERS)
    return result

def _valid_record(value):
    return (isinstance(value, dict)
        and isinstance(value.get('section'), str)
        and type(value.get('revision')) is int and value['revision']>0
        and isinstance(value.get('value'), (dict, list)))

@router.get('/catalog')
def reference_catalog(response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    result = _call(db, user, 'admin_reference_defaults_catalog_v1', {})
    rows = result.get('defaults')
    if (not isinstance(rows, list) or not all(_valid_record(r) for r in rows)
        or len({r['section'] for r in rows})!=len(rows)):
        raise HTTPException(502, {'reason':'invalid_reference_catalog'}, headers=HEADERS)
    return result

@router.post('/save')
def reference_save(body: ReferenceSave, response: Response,
                   db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    result = _call(db, user, 'admin_reference_defaults_save_v1', {
        'p_section': body.section,
        'p_expected_revision': body.expected_revision,
        'p_value': body.value,
    })
    row = result.get('default')
    changed = result.get('changed')
    if (not _valid_record(row) or row['section']!=body.section
        or type(changed) is not bool
        or row['revision']!=body.expected_revision+int(changed)
        or row['value']!=body.value):
        raise HTTPException(502, {'reason':'invalid_reference_save_response'}, headers=HEADERS)
    return result

@router.get('/history')
def reference_history(section: ReferenceSection, response: Response,
                      limit: int=Query(50, ge=1, le=100),
                      db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    result = _call(db, user, 'admin_reference_defaults_history_v1', {
        'p_section': section, 'p_limit': limit,
    })
    rows = result.get('history')
    if (not isinstance(rows, list) or len(rows)>limit
        or any(not isinstance(r,dict) or r.get('section')!=section for r in rows)):
        raise HTTPException(502, {'reason':'invalid_reference_history'}, headers=HEADERS)
    return result
