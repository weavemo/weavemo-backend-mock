# routers/daily_mystery.py
"""Private D26 photo missions. All access is scoped to the authenticated user."""
import logging
from uuid import uuid4
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal
from datetime import date
from dependencies.admin import require_admin
from fastapi.responses import Response
from db.database import get_supabase
from dependencies.auth import get_current_user
from services.post_image import MAX_UPLOAD_BYTES, prepare_post_image

router = APIRouter()
logger = logging.getLogger(__name__)
BUCKET = "d26-mystery-private"


def _uid(user):
    return int(user["user_id"])


def _entry(db, uid, entry_id):
    rows = (db.table("d26_mystery_entries").select("id,user_id,storage_path,completed_at")
            .eq("id", entry_id).eq("user_id", uid).limit(1).execute().data or [])
    if not rows:
        raise HTTPException(404, "Mystery not found")
    return rows[0]


@router.post("/today")
def today(tz_offset_min: int = Query(..., ge=-840, le=840),
          user=Depends(get_current_user), db=Depends(get_supabase)):
    try:
        result = db.rpc("d26_assign_today", {"p_user_id": _uid(user),
                      "p_tz_offset_min": tz_offset_min}).execute().data
        if not isinstance(result, dict) or not isinstance(result.get("id"), int):
            raise ValueError("Invalid assignment")
        return result
    except Exception as exc:
        logger.exception("D26 assignment failed")
        raise HTTPException(503, "Mystery unavailable") from exc


@router.post("/{entry_id}/photo")
def submit_photo(entry_id: int, file: UploadFile = File(...),
                 user=Depends(get_current_user), db=Depends(get_supabase)):
    uid = _uid(user)
    entry = _entry(db, uid, entry_id)
    if entry["completed_at"]:
        return {"ok": True, "replayed": True, "tokens": 0}
    processed = prepare_post_image(file.file.read(MAX_UPLOAD_BYTES + 1))
    path = f"{uid}/{entry_id}/{uuid4().hex}.webp"
    bucket = db.storage.from_(BUCKET)
    try:
        bucket.upload(path=path, file=processed, file_options={
            "content-type": "image/webp", "upsert": "false", "cache-control": "0"})
    except Exception as exc:
        logger.exception("D26 upload failed")
        raise HTTPException(503, "Photo upload unavailable") from exc
    try:
        result = db.rpc("d26_complete_photo", {"p_user_id": uid,
                     "p_entry_id": entry_id, "p_storage_path": path}).execute().data
    except Exception as exc:
        # A timeout can occur after commit; never delete a potentially committed image.
        logger.exception("D26 completion uncertain; photo retained for reconciliation")
        raise HTTPException(503, "Completion uncertain; refresh before retrying") from exc
    if not isinstance(result, dict):
        raise HTTPException(503, "Completion response invalid")
    if not result.get("ok"):
        try:
            bucket.remove([path])
        except Exception:
            logger.exception("D26 unused photo cleanup failed")
        raise HTTPException(409, result.get("reason", "Could not complete"))
    if result.get("replayed"):
        try:
            bucket.remove([path])
        except Exception:
            logger.exception("D26 replay photo cleanup failed")
    return result


@router.get("/album")
def album(user=Depends(get_current_user), db=Depends(get_supabase)):
    try:
        # Fetch every completed photo in bounded batches. Supabase/PostgREST may
        # cap a single response at 1,000 rows; the scrapbook needs older photos too.
        rows = []
        batch_size = 500
        while True:
            batch = (db.table("d26_mystery_entries")
                     .select("id,local_date,prompt_id,completed_at,reflection_note,is_favorite")
                     .eq("user_id", _uid(user)).not_.is_("completed_at", "null")
                     .order("completed_at", desc=True).order("id", desc=True)
                     .range(len(rows), len(rows) + batch_size - 1)
                     .execute().data or [])
            rows.extend(batch)
            if len(batch) < batch_size:
                break
        prompts = (db.table("d26_mystery_prompts")
                   .select("id,title_ko,title_en,reflection_ko,reflection_en,album_theme")
                   .execute().data or [])
        lookup = {int(p["id"]): p for p in prompts}
        awards = (db.table("d26_memory_awards")
                  .select("milestone,reward_key,granted_at")
                  .eq("user_id", _uid(user)).order("milestone").execute().data or [])
        items = [{**row, "prompt": lookup.get(row["prompt_id"])} for row in (rows or [])]
        count_result = (db.table("d26_mystery_entries").select("id", count="exact", head=True)
                        .eq("user_id", _uid(user)).not_.is_("completed_at", "null").execute())
        return {"items": items, "awards": awards, "count": count_result.count or 0}
    except Exception as exc:
        logger.exception("D26 album lookup failed")
        raise HTTPException(503, "Album unavailable") from exc


@router.get("/{entry_id}/photo")
def get_photo(entry_id: int, user=Depends(get_current_user), db=Depends(get_supabase)):
    entry = _entry(db, _uid(user), entry_id)
    if not entry["completed_at"] or not entry["storage_path"]:
        raise HTTPException(404, "Photo not found")
    try:
        content = db.storage.from_(BUCKET).download(entry["storage_path"])
    except Exception as exc:
        logger.exception("D26 photo read failed")
        raise HTTPException(503, "Photo unavailable") from exc
    return Response(content=content, media_type="image/webp", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


class ReflectionUpdate(BaseModel):
    note: str = Field(max_length=500)


@router.patch("/{entry_id}/reflection")
def update_reflection(entry_id: int, payload: ReflectionUpdate,
                      user=Depends(get_current_user), db=Depends(get_supabase)):
    uid = _uid(user)
    entry = _entry(db, uid, entry_id)
    if not entry["completed_at"]:
        raise HTTPException(409, "Complete the photo mission first")
    try:
        db.table("d26_mystery_entries").update({
            "reflection_note": payload.note.strip()
        }).eq("id", entry_id).eq("user_id", uid).execute()
        return {"ok": True}
    except Exception as exc:
        logger.exception("D26 reflection save failed")
        raise HTTPException(503, "Could not save reflection") from exc


class FavoriteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    favorite: bool = Field(strict=True)


@router.patch("/{entry_id}/favorite")
def update_favorite(entry_id: int, payload: FavoriteUpdate,
                    user=Depends(get_current_user), db=Depends(get_supabase)):
    uid = _uid(user)
    entry = _entry(db, uid, entry_id)
    if not entry["completed_at"]:
        raise HTTPException(409, "Complete the photo mission first")
    try:
        db.table("d26_mystery_entries").update({
            "is_favorite": payload.favorite
        }).eq("id", entry_id).eq("user_id", uid).not_.is_("completed_at", "null").execute()
        return {"ok": True, "favorite": payload.favorite}
    except Exception as exc:
        logger.exception("D45 favorite save failed")
        raise HTTPException(503, "Could not save favorite") from exc


class AlbumDecorationUpdate(BaseModel):
    cover: str = Field(pattern=r"^(classic|storybook|starlight)$")
    frame: str = Field(pattern=r"^(none|memory)$")


@router.get("/album/decoration")
def get_album_decoration(user=Depends(get_current_user), db=Depends(get_supabase)):
    try:
        rows = (db.table("d26_album_decorations").select("cover,frame")
                .eq("user_id", _uid(user)).limit(1).execute().data or [])
        return rows[0] if rows else {"cover": "classic", "frame": "none"}
    except Exception as exc:
        logger.exception("D26 album decoration lookup failed")
        raise HTTPException(503, "Album decoration unavailable") from exc


@router.put("/album/decoration")
def put_album_decoration(payload: AlbumDecorationUpdate,
                         user=Depends(get_current_user), db=Depends(get_supabase)):
    uid = _uid(user)
    required = {"storybook": 7, "starlight": 100, "memory": 30}
    try:
        awards = (db.table("d26_memory_awards").select("milestone")
                  .eq("user_id", uid).execute().data or [])
        unlocked = {int(row["milestone"]) for row in awards}
        if ((payload.cover in required and required[payload.cover] not in unlocked)
                or (payload.frame in required and required[payload.frame] not in unlocked)):
            raise HTTPException(403, "Decoration is locked")
        db.table("d26_album_decorations").upsert({
            "user_id": uid, "cover": payload.cover, "frame": payload.frame
        }, on_conflict="user_id").execute()
        return {"cover": payload.cover, "frame": payload.frame}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("D26 album decoration save failed")
        raise HTTPException(503, "Could not save album decoration") from exc


# D45: server-authoritative hidden object game. Legacy D26 endpoints remain registered.
class MysteryGameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tz_offset_min: int = Field(strict=True, ge=-840, le=840)
    action: Literal["status", "start", "find"]
    local_date: date | None = None
    attempt: int | None = Field(default=None, strict=True, ge=1)
    x: int | None = Field(default=None, strict=True, ge=0, le=10000)
    y: int | None = Field(default=None, strict=True, ge=0, le=10000)

    @model_validator(mode="after")
    def check_action(self):
        guess = (self.attempt, self.x, self.y)
        if self.action == "find":
            if self.local_date is None or any(v is None for v in guess):
                raise ValueError("Incomplete guess")
        elif any(v is not None for v in guess):
            raise ValueError("Unexpected guess")
        elif (self.action == "start") != (self.local_date is not None):
            raise ValueError("Invalid date binding")
        return self


class MysteryGameSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(strict=True, ge=1, le=2147483646)
    four_seconds: int = Field(strict=True, ge=30, le=600)
    five_seconds: int = Field(strict=True, ge=30, le=600)
    retry_minutes: int = Field(strict=True, ge=30, le=720)

    @model_validator(mode="after")
    def ordered_times(self):
        if not self.four_seconds <= self.five_seconds:
            raise ValueError("Invalid duration order")
        return self


def _game_rpc(db, name, params):
    try:
        response = db.rpc(name, params).execute().data
    except Exception:
        logger.warning("D45 mystery game RPC unavailable")
        raise HTTPException(503, "Mystery game unavailable") from None
    if not isinstance(response, dict) or type(response.get("ok")) is not bool:
        raise HTTPException(503, "Mystery game response invalid")
    if not response["ok"]:
        reason = response.get("reason")
        if reason == "admin_required":
            raise HTTPException(403, "Admin access required")
        if reason == "version_conflict":
            raise HTTPException(409, "Settings changed")
        if reason == "invalid_settings":
            raise HTTPException(422, "Invalid settings")
        raise HTTPException(503, "Mystery game unavailable")
    return response


@router.post("/game")
def mystery_game(payload: MysteryGameRequest, response: Response,
                 user=Depends(get_current_user), db=Depends(get_supabase)):
    response.headers["Cache-Control"] = "private, no-store"
    result = _game_rpc(db, "d45_mystery_play_v2", {
        "p_user_id": _uid(user), "p_tz_offset_min": payload.tz_offset_min,
        "p_action": payload.action,
        "p_local_date": payload.local_date.isoformat() if payload.local_date else None,
        "p_attempt": payload.attempt, "p_x": payload.x, "p_y": payload.y,
    })
    allowed = {"ok","enabled","phase","server_now","mission","local_date",
               "attempt","seconds","retry_minutes","deadline","retry_at","image_path","targets","found",
               "wrong_seconds","penalty_applied"}
    targets = result.get("targets", [])
    if (set(result) - allowed or not isinstance(targets, list)
        or any(not isinstance(t, dict) or set(t) != {"id", "ko", "en"} for t in targets)):
        raise HTTPException(503, "Mystery game response invalid")
    if any(type(result.get(k, 0)) is not int or result.get(k, 0) not in (0, 5, 10)
           for k in ("wrong_seconds", "penalty_applied")):
        raise HTTPException(503, "Mystery game response invalid")
    if result.get("penalty_applied", 0) not in (0, result.get("wrong_seconds", 0)):
        raise HTTPException(503, "Mystery game response invalid")
    mission = result.get("mission")
    mission_keys = {"id", "local_date", "title_ko", "title_en", "instruction_ko", "instruction_en",
                    "reflection_ko", "reflection_en", "reward_tokens", "completed", "has_photo"}
    if mission is not None and (not isinstance(mission, dict) or set(mission) != mission_keys):
        raise HTTPException(503, "Mystery game response invalid")
    return result


@router.get("/admin/game")
def read_mystery_game_settings(response: Response, user=Depends(require_admin), db=Depends(get_supabase)):
    response.headers["Cache-Control"] = "private, no-store"
    return _game_rpc(db, "d45_mystery_admin_read_v1", {"p_admin_id": _uid(user)})


@router.put("/admin/game")
def save_mystery_game_settings(payload: MysteryGameSettings, response: Response,
                                user=Depends(require_admin), db=Depends(get_supabase)):
    response.headers["Cache-Control"] = "private, no-store"
    return _game_rpc(db, "d45_mystery_admin_save_v1", {
        "p_admin_id": _uid(user), "p_expected": payload.version,
        "p_four": payload.four_seconds,
        "p_five": payload.five_seconds, "p_retry": payload.retry_minutes,
    })
