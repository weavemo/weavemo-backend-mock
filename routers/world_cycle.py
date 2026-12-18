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


@router.get("/cycle/status")
def get_world_cycle_status(
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
) -> dict[str, bool]:
    try:
        user_id = current_user["user_id"]

        if type(user_id) is not int or not 1 <= user_id <= 9223372036854775807:
            raise ValueError("Invalid authenticated user ID")

        rows = (
            supabase.table("world_v2_settings")
            .select("enabled")
            .eq("key", "default")
            .execute()
            .data
        )

        if (
            not isinstance(rows, list)
            or len(rows) != 1
            or not isinstance(rows[0], dict)
            or type(rows[0].get("enabled")) is not bool
        ):
            raise ValueError("Invalid world V2 setting")

        enabled = rows[0]["enabled"]

    except Exception as error:
        logger.warning(
            "World cycle status lookup failed: %s",
            type(error).__name__,
        )

        raise HTTPException(
            status_code=503,
            detail="Could not load world cycle status",
            headers={"Cache-Control": "private, no-store"},
        ) from error

    response.headers["Cache-Control"] = "private, no-store"

    return {"enabled": enabled}


# W02-C5-7G-1 BEGIN
from uuid import UUID
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class WorldEggAcquireRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    acquisition_type: Literal["free", "purchase"]
    expected_price: int = Field(
        ge=0, le=9223372036854775807, strict=True
    )
    config_version: int = Field(
        ge=1, le=2147483647, strict=True
    )


def _egg_rpc(db, procedure, user_id, **params):
    if type(user_id) is not int or not (
        1 <= user_id <= 9223372036854775807
    ):
        raise ValueError("Invalid authenticated user ID")

    result = db.rpc(
        procedure,
        {"p_user_id": user_id, **params},
    ).execute().data

    if not isinstance(result, dict):
        raise ValueError("Invalid egg RPC response")

    return result


@router.get("/egg/eligibility")
def get_world_egg_eligibility(
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    response.headers["Cache-Control"] = "private, no-store"

    try:
        return _egg_rpc(
            supabase,
            "get_world_egg_eligibility_v2",
            current_user["user_id"],
        )
    except Exception as error:
        logger.exception("World egg eligibility failed")
        raise HTTPException(
            status_code=503,
            detail="Could not load egg eligibility",
            headers={"Cache-Control": "private, no-store"},
        ) from error


@router.post("/egg/acquire")
def acquire_world_egg(
    body: WorldEggAcquireRequest,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    response.headers["Cache-Control"] = "private, no-store"

    if body.acquisition_type == "free" and body.expected_price != 0:
        raise HTTPException(
            status_code=422,
            detail="Free egg price must be zero",
        )

    try:
        return _egg_rpc(
            supabase,
            "acquire_world_egg_v2",
            current_user["user_id"],
            p_request_id=str(body.request_id),
            p_acquisition_type=body.acquisition_type,
            p_expected_price=body.expected_price,
            p_expected_config_version=body.config_version,
        )
    except Exception as error:
        logger.exception("World egg acquisition failed")
        raise HTTPException(
            status_code=503,
            detail="Could not acquire egg",
            headers={"Cache-Control": "private, no-store"},
        ) from error

# W02-C5-7G-1 END


# W02-C5-7G-3 BEGIN

class LifecycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lifecycle_id: UUID


class LifecycleWarmRequest(LifecycleRequest):
    tz_offset_min: int = Field(default=0, ge=-840, le=840)


class LifecycleHeartbeatRequest(LifecycleWarmRequest):
    connection_id: UUID
    active: bool


class LifecycleBlanketRequest(LifecycleRequest):
    slot_number: int = Field(ge=1, strict=True)
    request_id: UUID


class LifecycleCareRequest(LifecycleWarmRequest):
    action: Literal[
        "feed", "water", "play",
        "sleep", "comfort", "praise"
    ]
    request_id: UUID


def _lifecycle_rpc(
    response, db, current_user, procedure, **params
):
    response.headers["Cache-Control"] = "private, no-store"

    try:
        return _egg_rpc(
            db,
            procedure,
            current_user["user_id"],
            **params,
        )
    except Exception as error:
        logger.exception("World lifecycle RPC failed: %s", procedure)
        raise HTTPException(
            status_code=503,
            detail="Could not complete companion operation",
            headers={"Cache-Control": "private, no-store"},
        ) from error


@router.get("/v2/companion/growth")
def get_lifecycle_growth(
    lifecycle_id: UUID,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    return _lifecycle_rpc(
        response, supabase, current_user,
        "get_companion_growth_status_v2",
        p_lifecycle_id=str(lifecycle_id),
    )


@router.post("/v2/companion/warm")
def warm_lifecycle_companion(
    body: LifecycleWarmRequest,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    return _lifecycle_rpc(
        response, supabase, current_user,
        "warm_my_companion_v2",
        p_lifecycle_id=str(body.lifecycle_id),
        p_tz_offset_min=body.tz_offset_min,
    )


@router.post("/v2/companion/growth/heartbeat")
def heartbeat_lifecycle_companion(
    body: LifecycleHeartbeatRequest,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    return _lifecycle_rpc(
        response, supabase, current_user,
        "heartbeat_companion_growth_v2",
        p_lifecycle_id=str(body.lifecycle_id),
        p_connection_id=str(body.connection_id),
        p_tz_offset_min=body.tz_offset_min,
        p_active=body.active,
    )


@router.post("/v2/companion/hatch")
def hatch_lifecycle_companion(
    body: LifecycleRequest,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    return _lifecycle_rpc(
        response, supabase, current_user,
        "hatch_my_companion_v2",
        p_lifecycle_id=str(body.lifecycle_id),
    )


@router.post("/v2/companion/blankets/install")
def install_lifecycle_blanket(
    body: LifecycleBlanketRequest,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    return _lifecycle_rpc(
        response, supabase, current_user,
        "install_companion_blanket_v2",
        p_lifecycle_id=str(body.lifecycle_id),
        p_slot_number=body.slot_number,
        p_request_id=str(body.request_id),
    )


@router.post("/v2/companion/lamp/install")
def install_lifecycle_lamp(
    body: LifecycleRequest,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    return _lifecycle_rpc(
        response, supabase, current_user,
        "install_companion_lamp_v2",
        p_lifecycle_id=str(body.lifecycle_id),
    )


@router.get("/v2/companion/care")
def get_lifecycle_energy(
    response: Response,
    tz_offset_min: int = 0,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    if not -840 <= tz_offset_min <= 840:
        raise HTTPException(
            status_code=422,
            detail="Invalid timezone offset",
        )

    progress = _lifecycle_rpc(
        response, supabase, current_user,
        "get_companion_energy_status_local_v1",
        p_tz_offset_min=tz_offset_min,
    )
    return {"progress": progress}


@router.post("/v2/companion/care")
def care_lifecycle_companion(
    body: LifecycleCareRequest,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    return _lifecycle_rpc(
        response, supabase, current_user,
        "perform_companion_care_v1",
        p_lifecycle_id=str(body.lifecycle_id),
        p_tz_offset_min=body.tz_offset_min,
        p_action=body.action,
        p_request_id=str(body.request_id),
    )


@router.post("/v2/friends/{target_user_id}/warm")
def help_friend_lifecycle(
    target_user_id: int,
    body: LifecycleRequest,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    response.headers["Cache-Control"] = "private, no-store"

    actor = current_user["user_id"]

    if (
        type(actor) is not int
        or not 1 <= actor <= 9223372036854775807
        or not 1 <= target_user_id <= 9223372036854775807
        or actor == target_user_id
    ):
        raise HTTPException(
            status_code=422,
            detail="Invalid friend request",
        )

    try:
        result = supabase.rpc(
            "help_friend_companion_v2",
            {
                "p_actor": actor,
                "p_target": target_user_id,
                "p_lifecycle_id": str(body.lifecycle_id),
            },
        ).execute().data

        if not isinstance(result, dict):
            raise ValueError("Invalid friend help response")

        return result

    except Exception as error:
        logger.exception("World friend help failed")
        raise HTTPException(
            status_code=503,
            detail="Could not complete friend help",
            headers={"Cache-Control": "private, no-store"},
        ) from error

# W02-C5-7G-3 END


# W02-C5-7G-6J BEGIN

@router.get("/v2/friends/{target_user_id}/egg-help-target")
def get_friend_egg_help_target(
    target_user_id: int,
    response: Response,
    current_user=Depends(get_current_user),
    supabase=Depends(get_supabase),
):
    headers = {"Cache-Control": "private, no-store"}

    try:
        actor = current_user["user_id"]

        if (
            type(actor) is not int
            or not 1 <= actor <= 9223372036854775807
            or not 1 <= target_user_id <= 9223372036854775807
            or actor == target_user_id
        ):
            raise HTTPException(
                status_code=409,
                detail={"reason": "unavailable"},
                headers=headers,
            )

        result = supabase.rpc(
            "get_friend_egg_help_target_v2",
            {
                "p_actor": actor,
                "p_target": target_user_id,
            },
        ).execute().data

        if not isinstance(result, dict):
            raise ValueError("Invalid friend egg response")

        if result.get("ok") is False:
            raise HTTPException(
                status_code=409,
                detail={"reason": "unavailable"},
                headers=headers,
            )

        if (
            result.get("ok") is not True
            or not isinstance(result.get("lifecycle_id"), str)
            or type(result.get("requires_lifecycle")) is not bool
            or type(result.get("already_helped")) is not bool
        ):
            raise ValueError("Invalid friend egg values")

        response.headers["Cache-Control"] = "private, no-store"

        return {
            "ok": True,
            "lifecycle_id": str(UUID(result["lifecycle_id"])),
            "requires_lifecycle": result["requires_lifecycle"],
            "already_helped": result["already_helped"],
        }

    except HTTPException:
        raise

    except Exception as error:
        logger.exception("Friend egg lookup failed")
        raise HTTPException(
            status_code=503,
            detail="Could not load friend egg",
            headers=headers,
        ) from error

# W02-C5-7G-6J END