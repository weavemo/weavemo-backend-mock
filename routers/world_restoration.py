from typing import Any
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from db.database import get_supabase
from dependencies.auth import get_current_user

router = APIRouter(prefix="/world/v2")
HEADERS = {"Cache-Control": "private, no-store"}

def identity(user):
    value = user.get("user_id")
    if type(value) is str and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 1 <= value <= 9223372036854775807:
        raise HTTPException(401, "Invalid identity", headers=HEADERS)
    return value

def rpc(db, name, params, reject=True):
    try:
        data = db.rpc(name, params).execute().data
        if not isinstance(data, dict) or type(data.get("ok")) is not bool:
            raise ValueError("Invalid response")
    except Exception:
        raise HTTPException(503, "World service unavailable", headers=HEADERS) from None
    if reject and not data["ok"]:
        reason = data.get("reason", "unavailable")
        raise HTTPException(403 if reason == "admin_required" else 409, {"reason": reason}, headers=HEADERS)
    return data

class Rental(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_key: str = Field(min_length=1, max_length=200)
    request_id: UUID
    expected_version: int = Field(strict=True, ge=1, le=2147483647)
    expected_price: int = Field(strict=True, ge=0, le=9223372036854775807)

class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: int = Field(strict=True, ge=1, le=9223372036854775807)
    sanctuary_id: UUID
    surface_key: str = Field(min_length=1, max_length=128)
    task_key: str = Field(pattern="^(clean|repair|remove|prime|finish)$")
    request_id: UUID
    expected_version: int = Field(strict=True, ge=1, le=2147483647)

class Publication(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(strict=True, ge=1, le=2147483647)
    config: dict[str, Any]

@router.get("/routes")
def routes(response: Response, db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    return rpc(db,"get_world_route_options_v2",{"p_user_id":identity(user)})

@router.get("/restoration/{sanctuary_id}")
def progress(sanctuary_id: UUID, response: Response, db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    return rpc(db,"get_sanctuary_restoration_v2",{"p_user_id":identity(user),"p_sanctuary_id":str(sanctuary_id)})

@router.post("/restoration/rent")
def rent(body: Rental, response: Response, db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    return rpc(db,"rent_restoration_tool_v2",{"p_user_id":identity(user),"p_product_key":body.product_key,"p_request_id":str(body.request_id),"p_expected_version":body.expected_version,"p_expected_price":body.expected_price})

@router.post("/restoration/complete")
def complete(body: Task, response: Response, db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    return rpc(db,"complete_restoration_task_v2",{"p_actor_id":identity(user),"p_owner_id":body.owner_id,"p_sanctuary_id":str(body.sanctuary_id),"p_surface_key":body.surface_key,"p_task_key":body.task_key,"p_request_id":str(body.request_id),"p_expected_version":body.expected_version})

@router.post("/admin/restoration/publish")
def publish(body: Publication, response: Response, db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    return rpc(db,"publish_world_restoration_config_v2",{"p_admin_id":identity(user),"p_expected_version":body.expected_version,"p_config":body.config})


# W02_BACKEND_COMPLETE
@router.get("/admin/restoration/config")
def read_config(response: Response, db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    return rpc(db, "get_world_restoration_config_v2", {"p_admin_id": identity(user)})

@router.get("/map")
def integrated_map(response: Response, db=Depends(get_supabase), user=Depends(get_current_user)):
    from services.world_map import load_world_map
    uid = identity(user)
    response.headers.update(HEADERS)
    try:
        state = load_world_map(db, uid).model_dump(mode="json")
        if state["enabled"]:
            state["exploration_eligibility"] = rpc(db, "get_world_route_options_v2", {"p_user_id": uid})
            for sanctuary in state["sanctuaries"]:
                progress = rpc(db, "get_sanctuary_restoration_v2", {"p_user_id": uid, "p_sanctuary_id": sanctuary["sanctuary_id"]})
                sanctuary["restoration"] = progress
                sanctuary["sanctuary_level"] = progress.get("sanctuary_level")
        return state
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "World map unavailable", headers=HEADERS) from None


# W03-04B: authenticated owner-only restoration task list
@router.get("/restoration/{sanctuary_id}/tasks")
def restoration_tasks(sanctuary_id: UUID, response: Response, db=Depends(get_supabase), user=Depends(get_current_user)):
    response.headers.update(HEADERS)
    return rpc(db, "get_sanctuary_restoration_tasks_v2", {"p_user_id": identity(user), "p_sanctuary_id": str(sanctuary_id)})
