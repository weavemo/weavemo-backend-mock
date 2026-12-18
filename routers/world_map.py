"""Authenticated World V2 map endpoint."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response

from db.database import get_supabase
from dependencies.auth import get_current_user
from schemas.world_map import WorldMapResponse
from services.world_map import load_world_map


router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/map", response_model=WorldMapResponse)
def get_world_map(
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    try:
        state = load_world_map(
            supabase,
            current_user["user_id"],
        )

    except Exception as error:
        logger.warning(
            "World map lookup failed: %s",
            type(error).__name__,
        )

        raise HTTPException(
            status_code=503,
            detail="Could not load world map",
            headers={"Cache-Control": "private, no-store"},
        ) from error

    response.headers["Cache-Control"] = "private, no-store"

    return state

from pydantic import BaseModel, ConfigDict, Field
from routers.world_restoration import identity, rpc, HEADERS

class CodexClaim(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reward_key: str = Field(pattern=r'^[a-z][a-z0-9_]{0,127}$')
    expected_version: int = Field(strict=True, ge=1, le=2147483647)

@router.get('/codex')
def codex_progress(response: Response, user=Depends(get_current_user), db=Depends(get_supabase)):
    response.headers.update(HEADERS)
    return rpc(db, 'get_world_codex_progress_v1', {'p_user_id': identity(user)})

@router.post('/codex/claim')
def codex_claim(body: CodexClaim, response: Response, user=Depends(get_current_user), db=Depends(get_supabase)):
    response.headers.update(HEADERS)
    return rpc(db, 'claim_world_codex_reward_v1', {'p_user_id': identity(user), 'p_reward_key': body.reward_key, 'p_expected_version': body.expected_version})
