"""Read-only access to the authoritative World V2 map."""

from schemas.world_map import WorldMapResponse


def load_world_map(db, user_id: int) -> WorldMapResponse:
    if type(user_id) is not int or not 1 <= user_id <= 9223372036854775807:
        raise ValueError("Invalid authenticated user ID")

    result = db.rpc(
        "get_world_map_v2",
        {"p_user_id": user_id},
    ).execute()

    if not isinstance(result.data, dict):
        raise ValueError("Invalid world map response")

    return WorldMapResponse.model_validate(result.data)
