"""Read-only access to the authoritative World V2 state."""

from schemas.world_cycle import WorldCycleResponse


def load_world_cycle(db, user_id: int) -> WorldCycleResponse:
    if type(user_id) is not int or not 1 <= user_id <= 9223372036854775807:
        raise ValueError("Invalid authenticated user ID")

    result = db.rpc(
        "get_world_cycle_v2",
        {"p_user_id": user_id},
    ).execute()

    if not isinstance(result.data, dict):
        raise ValueError("Invalid world cycle response")

    return WorldCycleResponse.model_validate(result.data)
