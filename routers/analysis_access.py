from fastapi import APIRouter, Depends
from dependencies.auth import get_current_user
from dependencies.premium import FEATURES, feature_allowed
from db.database import get_supabase

router = APIRouter(prefix="/analysis-access", tags=["analysis-access"])


@router.get("")
def get_analysis_access(current_user=Depends(get_current_user)):
    # get_current_user reads the current users.plan from the database.
    db = get_supabase()
    return {"premium": current_user.get("plan") == "premium",
            "features": {key: feature_allowed(db, current_user["user_id"], key) for key in FEATURES}}
