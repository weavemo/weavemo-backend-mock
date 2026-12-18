# dependencies/auth.py

import logging
from time import perf_counter
import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import (
    HTTPBearer,
    HTTPAuthorizationCredentials,
)
from uuid import UUID

from config.settings import settings
from db.database import get_supabase


logger = logging.getLogger(__name__)
security = HTTPBearer()

# Thread-safe transport; authorization is passed per request, never stored in
# shared client headers, cookies or a mutable Supabase Auth session.
_auth_transport = httpx.Client(
    timeout=httpx.Timeout(10.0, connect=5.0),
    limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
    follow_redirects=False,
)


def _unauthorized():
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="session_expired",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _auth_unavailable():
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Auth backend unavailable",
    )


def verify_access_user(token: str) -> tuple[str, str]:
    # Only a user access JWT may be used here, never an API key. The Auth
    # server validates its signature, expiry and user/session identity.
    if (
        not isinstance(token, str)
        or len(token) > 16384
        or token.count(".") != 2
        or any(not part for part in token.split("."))
        or any(char.isspace() for char in token)
    ):
        raise _unauthorized()
    try:
        response = _auth_transport.get(
            f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1/user",
            headers={
                "apikey": settings.SUPABASE_PUBLISHABLE_KEY,
                "Authorization": f"Bearer {token}",
            },
        )
    except httpx.HTTPError:
        logger.warning("Auth token verification transport failed")
        raise _auth_unavailable() from None

    if response.status_code in (400, 401, 403):
        raise _unauthorized()
    if response.status_code != 200:
        logger.warning("Auth token verification unavailable: status=%s", response.status_code)
        raise _auth_unavailable()

    try:
        user = response.json()
        if not isinstance(user, dict):
            raise ValueError("Unexpected user response")
        auth_uid = str(UUID(str(user["id"])))
        email = user.get("email")
    except (ValueError, KeyError, TypeError, AttributeError):
        logger.warning("Auth token verification returned an invalid user response")
        raise _auth_unavailable() from None

    if user.get("role") != "authenticated" or not isinstance(email, str) or not email.strip():
        raise _unauthorized()
    return auth_uid, email



def fetch_user_rows(supabase, auth_uid: str):
    # 읽기 요청만 연결 오류 발생 시 한 번 재시도한다.
    for attempt in range(2):
        try:
            result = (
                supabase.table("users")
                .select(
                    "id, plan, nickname, profile_image_url"
                )
                .eq("auth_uid", auth_uid)
                .limit(1)
                .execute()
            )

            return result.data or []

        except (
            httpx.TimeoutException,
            httpx.NetworkError,
            httpx.RemoteProtocolError,
        ):
            if attempt == 1:
                raise

            logger.warning(
                "Auth user lookup connection failed; retrying once"
            )


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(security),
    supabase=Depends(get_supabase),
):
    auth_uid, email = verify_access_user(creds.credentials)

    try:
        lookup_started = perf_counter()
        rows = fetch_user_rows(supabase, auth_uid)
        print(
            f"[auth timing] user_lookup="
            f"{(perf_counter() - lookup_started) * 1000:.1f}ms",
            flush=True,
        )
    except Exception:
        logger.warning("Auth user lookup failed")

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Auth backend unavailable",
        )

    if rows:
        user = rows[0]
    else:
        # 생성 요청은 자동 재시도하지 않는다.
        try:
            result = (
                supabase.table("users")
                .insert({
                    "auth_uid": auth_uid,
                    "email": email,
                    "nickname": (
                        email.split("@")[0]
                        if email
                        else "user"
                    ),
                })
                .execute()
            )

            if not result.data:
                raise RuntimeError(
                    "User creation returned no user"
                )

            user = result.data[0]

        except Exception:
            logger.warning("Auth user creation failed")

            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="User creation failed",
            )

    return {
        "user_id": user["id"],
        "auth_uid": auth_uid,
        "email": email,
        "plan": user.get("plan") or "free",
        "nickname": user.get("nickname"),
        "profile_image_url": user.get("profile_image_url"),
    }
