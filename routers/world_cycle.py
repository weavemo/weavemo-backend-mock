"""Authenticated World V2 state endpoint."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response

from db.database import get_supabase
from dependencies.auth import get_current_user
from schemas.world_cycle import WorldCycleResponse
from services.world_cycle import load_world_cycle


router = APIRouter()
logger = logging.getLogger(__name__)


@router.get(
    "/cycle",
    response_model=WorldCycleResponse,
)
def get_world_cycle(
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    try:
        state = load_world_cycle(
            supabase,
            current_user["user_id"],
        )
    except Exception as error:
        logger.exception("World cycle lookup failed")

        raise HTTPException(
            status_code=503,
            detail="Could not load world cycle",
            headers={"Cache-Control": "private, no-store"},
        ) from error

    response.headers["Cache-Control"] = "private, no-store"

    return state
