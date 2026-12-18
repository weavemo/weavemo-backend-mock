"""Server-side access checks for persistent sanctuaries."""

import logging
from uuid import UUID

from fastapi import HTTPException
from schemas.world_map import CATALOG

logger = logging.getLogger(__name__)

DESTINATION_BY_DECOR = {
    decor: destination
    for destination, decor in CATALOG
}

NO_STORE = {"Cache-Control": "private, no-store"}


def check_sanctuary_access(
    db, user_id, decor_key, legacy_check
):
    try:
        if (
            type(user_id) is not int
            or not 1 <= user_id <= 9223372036854775807
        ):
            raise ValueError("Invalid authenticated identity")

        if decor_key not in DESTINATION_BY_DECOR:
            raise ValueError("Invalid destination")

        settings = (
            db.table("world_v2_settings")
            .select("enabled")
            .eq("key", "default")
            .execute()
            .data
        )

        if (
            not isinstance(settings, list)
            or len(settings) != 1
            or not isinstance(settings[0], dict)
            or type(settings[0].get("enabled")) is not bool
        ):
            raise ValueError("Invalid World V2 setting")

        enabled = settings[0]["enabled"]

        if enabled:
            destination = DESTINATION_BY_DECOR[decor_key]

            rows = (
                db.table("world_sanctuaries")
                .select("id,user_id,destination_key")
                .eq("user_id", user_id)
                .eq("destination_key", destination)
                .limit(2)
                .execute()
                .data
            )

            if not isinstance(rows, list) or len(rows) > 1:
                raise ValueError("Invalid sanctuary records")

            if rows:
                row = rows[0]

                if (
                    not isinstance(row, dict)
                    or type(row.get("user_id")) is not int
                    or row["user_id"] != user_id
                    or row.get("destination_key") != destination
                    or not isinstance(row.get("id"), str)
                ):
                    raise ValueError("Invalid sanctuary ownership")

                UUID(row["id"])

    except Exception as error:
        logger.warning(
            "Sanctuary access lookup failed: %s",
            type(error).__name__,
        )

        raise HTTPException(
            status_code=503,
            detail="Could not verify sanctuary access",
            headers=NO_STORE,
        ) from error

    if not enabled:
        return legacy_check(db, user_id, decor_key)

    if not rows:
        raise HTTPException(
            status_code=403,
            detail="Sanctuary is not owned by this user",
            headers=NO_STORE,
        )
