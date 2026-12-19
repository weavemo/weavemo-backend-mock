# routers/moment_frames.py
"""One post reference per owned destination. Never expose album originals."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from db.database import get_supabase
from dependencies.auth import get_current_user
from routers.decor import check_access
from routers.post_media import get_post_image
from routers.sanctuary_visits import get_sanctuary_visit_v2, visit_sanctuary
from services.post_access import require_post_access

router = APIRouter(prefix="/world/moment-frames", tags=["Moment Frames"])
Destination = Literal[
    "airplane", "station", "cruise", "barn",
    "lighthouse", "hanok", "observatory", "windmill",
]
MAX_ID = 9223372036854775807
TABLE = "world_moment_frames"
HEADERS = {"Cache-Control": "private, no-store"}
VISIBILITIES = {"public", "friends", "private"}
PAGE_SIZE = 40


def error(status=503):
    return HTTPException(
        status,
        {
            401: "Invalid user identity",
            403: "Moment frame unavailable",
            404: "Moment frame unavailable",
            422: "Invalid post reference",
            503: "Moment frame service unavailable",
        }[status],
        headers=HEADERS,
    )


def int_id(value):
    # DB IDs must be exact integers; decimal strings are accepted at API boundaries.
    if type(value) is str and value.isascii() and value.isdecimal() and len(value) <= 19:
        value = int(value)
    if type(value) is not int or not 1 <= value <= MAX_ID:
        raise ValueError("Invalid ID")
    return value


def actor(user):
    try:
        return int_id(user["user_id"])
    except (KeyError, ValueError, TypeError):
        raise error(401) from None


def rows(query):
    try:
        data = query.execute().data
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise ValueError("Invalid response")
        return data
    except Exception:
        raise error() from None


def db_call(function):
    try:
        return function()
    except HTTPException as exc:
        # Never print underlying storage/database details or expose cacheable failures.
        raise HTTPException(exc.status_code, exc.detail, headers=HEADERS) from None
    except Exception:
        raise error() from None


def owner_access(db, user, destination):
    uid = actor(user)
    db_call(lambda: check_access(db, uid, destination))
    return uid


def world_v2_enabled(db):
    result = rows(db.table("world_v2_settings").select("enabled").eq("key", "default").limit(2))
    if len(result) != 1 or type(result[0].get("enabled")) is not bool:
        raise error()
    return result[0]["enabled"]


def visitor_access(db, user, response, owner_id, destination, sanctuary_id):
    if actor(user) == owner_id:
        raise error(404)
    enabled = world_v2_enabled(db)
    if enabled:
        if sanctuary_id is None:
            raise error(404)
        result = db_call(lambda: get_sanctuary_visit_v2(
            response=response, sanctuary_id=sanctuary_id, owner_id=owner_id, db=db, user=user,
        ))
    else:
        if sanctuary_id is not None:
            raise error(404)
        result = db_call(lambda: visit_sanctuary(
            response=response, owner_id=owner_id, db=db, user=user,
        ))
    try:
        if (
            not isinstance(result, dict)
            or int_id(result.get("owner_id")) != owner_id
            or result.get("destination") != destination
            or (enabled and (result.get("sanctuary_id") != str(sanctuary_id)
                             or result.get("read_only") is not True))
        ):
            raise ValueError("Visit mismatch")
    except ValueError:
        raise error(404) from None


def eligible_post(db, user, owner_id, post_id):
    """Authorization must be checked every time, including after publication changes.

    A world exhibit necessarily reveals its owner's identity; anonymous posts must
    never be used even when readable. Private posts are viewable only by their owner.
    """
    # Read the exact fields needed by frames. The existing access helper may
    # intentionally return a minimal projection without anonymous-post metadata.
    current = rows(db.table("posts").select("id,user_id,is_anon,visibility").eq("id", post_id).limit(2))
    if len(current) != 1:
        return False
    post = current[0]
    try:
        valid = (
            int_id(post.get("id")) == post_id
            and int_id(post.get("user_id")) == owner_id
            and post.get("is_anon") is False
            and post.get("visibility") in VISIBILITIES
            and (post.get("visibility") != "private" or actor(user) == owner_id)
        )
    except (ValueError, TypeError):
        return False
    if not valid:
        return False
    try:
        authorized = require_post_access(db, post_id, user)
    except HTTPException as exc:
        if exc.status_code in (403, 404):
            return False
        raise HTTPException(exc.status_code, exc.detail, headers=HEADERS) from None
    except Exception:
        raise error() from None
    try:
        if not isinstance(authorized, dict) or int_id(authorized.get("user_id")) != owner_id:
            return False
        # Do not project a link if a concurrent post edit was already observed.
        for field in ("id", "visibility", "is_anon"):
            if field in authorized and authorized[field] != post[field]:
                return False
    except (ValueError, TypeError):
        return False
    media = rows(db.table("post_media").select("id").eq("post_id", post_id).limit(1))
    return bool(media)


def load_frame(db, user, owner_id, destination):
    found = rows(
        db.table(TABLE).select("post_id")
        .eq("owner_id", owner_id).eq("destination", destination).limit(2)
    )
    if not found:
        return {"frame": None}
    if len(found) != 1:
        raise error()
    try:
        post_id = int_id(found[0].get("post_id"))
    except ValueError:
        raise error() from None
    if not eligible_post(db, user, owner_id, post_id):
        return {"frame": None}
    # Return only a verified reference, not author data, storage paths or URLs.
    return {"frame": {"post_id": str(post_id)}}


class FrameInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: str = Field(strict=True, pattern=r"^[1-9][0-9]{0,18}$")


@router.get("/{destination}")
def owner_frame(destination: Destination, response: Response,
                db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    uid = owner_access(db, user, destination)
    return db_call(lambda: load_frame(db, user, uid, destination))


@router.put("/{destination}")
def set_frame(destination: Destination, body: FrameInput, response: Response,
              db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    uid = owner_access(db, user, destination)
    try:
        post_id = int_id(body.post_id)
    except ValueError:
        raise error(422) from None
    if not db_call(lambda: eligible_post(db, user, uid, post_id)):
        raise error(404)
    # A fixed primary key makes repeated assignment idempotent. No economy writes.
    db_call(lambda: db.table(TABLE).upsert(
        {"owner_id": uid, "destination": destination, "post_id": post_id},
        on_conflict="owner_id,destination",
    ).execute())
    return db_call(lambda: load_frame(db, user, uid, destination))


@router.delete("/{destination}")
def clear_frame(destination: Destination, response: Response,
                db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    uid = owner_access(db, user, destination)
    db_call(lambda: db.table(TABLE).delete().eq("owner_id", uid).eq("destination", destination).execute())
    return {"frame": None}


@router.get("/{destination}/candidates")
def candidates(destination: Destination, response: Response,
               before: str | None = Query(default=None, pattern=r"^[1-9][0-9]{0,18}$"),
               db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    uid = owner_access(db, user, destination)
    try:
        cursor = int_id(before) if before is not None else None
    except ValueError:
        raise error(422) from None

    def fetch():
        query = (db.table("posts").select("id,user_id,title,is_anon,visibility")
                 .eq("user_id", uid).eq("is_anon", False)
                 .in_("visibility", sorted(VISIBILITIES)))
        if cursor is not None:
            query = query.lt("id", cursor)
        data = rows(query.order("id", desc=True).limit(PAGE_SIZE))
        ids = []
        parsed = []
        for post in data:
            pid = int_id(post["id"])
            if (
                int_id(post["user_id"]) != uid or post["is_anon"] is not False
                or post["visibility"] not in VISIBILITIES
                or (cursor is not None and pid >= cursor)
                or (ids and pid >= ids[-1])
            ):
                raise error()
            ids.append(pid)
            parsed.append((pid, str(post.get("title") or "")[:160], post["visibility"]))
        media = rows(db.table("post_media").select("post_id").in_("post_id", ids)) if ids else []
        photos = {int_id(row["post_id"]) for row in media}
        return {
            "items": [{"post_id": str(pid), "title": title, "visibility": visibility}
                      for pid, title, visibility in parsed if pid in photos],
            "next_before": str(ids[-1]) if len(ids) == PAGE_SIZE else None,
        }

    return db_call(fetch)


@router.get("/visit/{owner_id}/{destination}")
def visitor_frame(destination: Destination, response: Response,
                  owner_id: int = Path(ge=1, le=MAX_ID),
                  sanctuary_id: UUID | None = Query(default=None),
                  db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    db_call(lambda: visitor_access(db, user, response, owner_id, destination, sanctuary_id))
    return db_call(lambda: load_frame(db, user, owner_id, destination))


def frame_image(db, user, owner_id, destination, expected_post_id):
    try:
        expected = int_id(expected_post_id)
    except ValueError:
        raise error(422) from None
    current = load_frame(db, user, owner_id, destination)["frame"]
    if current is None or current["post_id"] != str(expected):
        raise error(404)
    # Existing authenticated media API rechecks post access and downloads from
    # its private bucket. Never disclose a storage URL/path to the client.
    return get_post_image(expected, current_user=user, supabase=db)


@router.get("/{destination}/image")
def owner_frame_image(destination: Destination,
                      post_id: str = Query(pattern=r"^[1-9][0-9]{0,18}$"),
                      db=Depends(get_supabase), user=Depends(get_current_user)):
    uid = owner_access(db, user, destination)
    return db_call(lambda: frame_image(db, user, uid, destination, post_id))


@router.get("/visit/{owner_id}/{destination}/image")
def visitor_frame_image(destination: Destination, response: Response,
                        owner_id: int = Path(ge=1, le=MAX_ID),
                        post_id: str = Query(pattern=r"^[1-9][0-9]{0,18}$"),
                        sanctuary_id: UUID | None = Query(default=None),
                        db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    db_call(lambda: visitor_access(db, user, response, owner_id, destination, sanctuary_id))
    return db_call(lambda: frame_image(db, user, owner_id, destination, post_id))
