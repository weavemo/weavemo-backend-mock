# weavemo-backend-mock/dependencies/premium.py
from fastapi import Depends, HTTPException, status
from dependencies.auth import get_current_user


def require_premium(current_user=Depends(get_current_user)):
    if current_user["plan"] != "premium":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Premium required",
        )
    return current_user


from db.database import get_supabase

FEATURES = ('community_post', 'community_comment', 'community_image',
            'analysis_30day', 'weekly_detail', 'premium_collection')

def feature_allowed(db, user_id, feature):
    try:
        value = db.rpc('premium_feature_allowed', {
            'p_user_id': user_id, 'p_feature_key': feature
        }).execute().data
        if type(value) is not bool:
            raise ValueError('Invalid permission response')
        return value
    except Exception as exc:
        raise HTTPException(503, 'Permission service unavailable') from exc

def require_feature(feature):
    def dependency(current_user=Depends(get_current_user), db=Depends(get_supabase)):
        if not feature_allowed(db, current_user['user_id'], feature):
            raise HTTPException(403, 'Premium required')
        return current_user
    return dependency
