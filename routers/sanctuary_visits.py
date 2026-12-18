# routers/sanctuary_visits.py

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, StrictBool

from db.database import get_supabase
from dependencies.auth import get_current_user

router = APIRouter()

MAX_BIGINT = 9223372036854775807


class VisitSettings(BaseModel):
    allow_friends: StrictBool


@router.get("/settings")
def get_settings(
    response: Response,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"

    rows = (
        db.table("sanctuary_visit_settings")
        .select("allow_friends")
        .eq("user_id", user["user_id"])
        .limit(1)
        .execute()
        .data
    )

    return {
        "allow_friends": bool(rows[0]["allow_friends"]) if rows else False
    }


@router.put("/settings")
def update_settings(
    body: VisitSettings,
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    from datetime import datetime, timezone

    db.table("sanctuary_visit_settings").upsert(
        {
            "user_id": user["user_id"],
            "allow_friends": body.allow_friends,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
        on_conflict="user_id",
    ).execute()

    return {"allow_friends": body.allow_friends}


@router.get("/visit/{owner_id}")
def visit_sanctuary(
    response: Response,
    owner_id: int = Path(ge=1, le=MAX_BIGINT),
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"

    result = db.rpc(
        "get_sanctuary_visit_v1",
        {
            "p_visitor": user["user_id"],
            "p_owner": owner_id,
        },
    ).execute().data

    if not isinstance(result, dict) or not result:
        raise HTTPException(
            status_code=404,
            detail="Sanctuary unavailable",
            headers={"Cache-Control": "private, no-store"},
        )

    return result


# W02-C5-8E-3: Permanent sanctuary visits

from uuid import UUID




def _visit_v2_error(status_code=503):
    return HTTPException(
        status_code=status_code,
        detail=(
            "Sanctuary unavailable"
            if status_code == 404
            else "Sanctuary service unavailable"
            if status_code == 503
            else "Invalid user identity"
        ),
        headers={"Cache-Control": "private, no-store"},
    )


def _visit_v2_user(user):
    try:
        raw = user["user_id"]

        if type(raw) is int:
            value = raw
        elif isinstance(raw, str) and raw.isascii() and raw.isdecimal():
            value = int(raw)
        else:
            raise ValueError("Invalid identity")

        if not 1 <= value <= MAX_BIGINT:
            raise ValueError("Invalid identity")

        return value

    except (KeyError, TypeError, ValueError, OverflowError):
        raise _visit_v2_error(401)


def _visit_v2_uuid(value):
    if not isinstance(value, str):
        raise ValueError("Invalid UUID")

    return str(UUID(value))


def _visit_v2_name(value, nullable=False):
    if value is None and nullable:
        return None

    if not isinstance(value, str):
        raise ValueError("Invalid name")

    return value


def _visit_v2_rpc(db, function, params):
    try:
        result = db.rpc(
            function, params
        ).execute().data
    except Exception:
        raise _visit_v2_error()

    if result is None:
        raise _visit_v2_error(404)

    if not isinstance(result, dict) or not result:
        raise _visit_v2_error()

    return result


def _visit_v2_catalog(destination, decor):
    pairs = {
        "airplane": "airplane",
        "train_station": "station",
        "cruise_ship": "cruise",
        "barn": "barn",
        "lighthouse": "lighthouse",
        "hanok": "hanok",
        "observatory": "observatory",
        "windmill": "windmill",
    }

    if (
        not isinstance(destination, str)
        or destination not in pairs
        or pairs[destination] != decor
    ):
        raise ValueError("Invalid destination")


def _visit_v2_owner(result, owner_id):
    if result["owner_id"] != str(owner_id):
        raise ValueError("Owner mismatch")

    return {
        "owner_id": str(owner_id),
        "nickname": _visit_v2_name(
            result["nickname"], nullable=True
        ),
    }


@router.get("/v2/visit/{owner_id}")
def list_sanctuary_visits_v2(
    response: Response,
    owner_id: int = Path(ge=1, le=MAX_BIGINT),
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    visitor = _visit_v2_user(user)

    if visitor == owner_id:
        raise _visit_v2_error(404)

    result = _visit_v2_rpc(
        db,
        "list_sanctuary_visits_v2",
        {
            "p_visitor": visitor,
            "p_owner": owner_id,
        },
    )

    try:
        output = _visit_v2_owner(result, owner_id)
        items = result["sanctuaries"]

        if not isinstance(items, list) or not 1 <= len(items) <= 8:
            raise ValueError("Invalid sanctuary list")

        sanctuaries = []
        seen_ids = set()
        seen_destinations = set()

        for item in items:
            sid = _visit_v2_uuid(item["sanctuary_id"])
            destination = item["destination_key"]
            decor = item["decor_key"]

            _visit_v2_catalog(destination, decor)

            if sid in seen_ids or destination in seen_destinations:
                raise ValueError("Duplicate sanctuary")

            count = item["resident_bird_count"]

            if type(count) is not int or count < 1:
                raise ValueError("Invalid resident count")

            seen_ids.add(sid)
            seen_destinations.add(destination)

            sanctuaries.append({
                "sanctuary_id": sid,
                "destination_key": destination,
                "decor_key": decor,
                "name_ko": _visit_v2_name(item["name_ko"]),
                "name_en": _visit_v2_name(item["name_en"]),
                "resident_bird_count": count,
            })

        output["sanctuaries"] = sanctuaries

    except (KeyError, TypeError, ValueError, AttributeError):
        raise _visit_v2_error()

    response.headers["Cache-Control"] = "private, no-store"
    return output


@router.get("/v2/visit/{owner_id}/{sanctuary_id}")
def get_sanctuary_visit_v2(
    response: Response,
    sanctuary_id: UUID,
    owner_id: int = Path(ge=1, le=MAX_BIGINT),
    db=Depends(get_supabase),
    user=Depends(get_current_user),
):
    visitor = _visit_v2_user(user)

    if visitor == owner_id:
        raise _visit_v2_error(404)

    result = _visit_v2_rpc(
        db,
        "get_sanctuary_visit_v2",
        {
            "p_visitor": visitor,
            "p_owner": owner_id,
            "p_sanctuary_id": str(sanctuary_id),
        },
    )

    try:
        output = _visit_v2_owner(result, owner_id)

        sid = _visit_v2_uuid(result["sanctuary_id"])

        if sid != str(sanctuary_id):
            raise ValueError("Sanctuary mismatch")

        destination = result["destination_key"]
        decor = result["destination"]

        _visit_v2_catalog(destination, decor)

        if result["read_only"] is not True:
            raise ValueError("Invalid visit permissions")

        decor_state = result["decor_state"]

        if decor_state is not None and not isinstance(decor_state, dict):
            raise ValueError("Invalid decoration state")

        residents = result["residents"]

        if not isinstance(residents, list) or not residents:
            raise ValueError("Invalid resident list")

        birds = []
        seen = set()

        for bird in residents:
            lifecycle = _visit_v2_uuid(bird["lifecycle_id"])

            if lifecycle in seen:
                raise ValueError("Duplicate resident")

            species = bird["species_key"]

            if not isinstance(species, str) or not species.strip():
                raise ValueError("Invalid species")

            phase = bird["growth_phase"]

            if type(phase) is not int or phase != 6:
                raise ValueError("Invalid resident phase")

            seen.add(lifecycle)

            birds.append({
                "lifecycle_id": lifecycle,
                "species_key": species,
                "nickname": _visit_v2_name(
                    bird["nickname"], nullable=True
                ),
                "growth_phase": phase,
            })

        output.update({
            "sanctuary_id": sid,
            "destination_key": destination,
            "destination": decor,
            "name_ko": _visit_v2_name(result["name_ko"]),
            "name_en": _visit_v2_name(result["name_en"]),
            "read_only": True,
            "decor_state": decor_state,
            "residents": birds,
        })

    except (KeyError, TypeError, ValueError, AttributeError):
        raise _visit_v2_error()

    response.headers["Cache-Control"] = "private, no-store"
    return output
