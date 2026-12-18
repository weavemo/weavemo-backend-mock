# weavemo-backend-mock/routers/admin_notes.py

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from db.database import get_supabase
from dependencies.admin import require_admin

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_BIGINT = 9223372036854775807

REPORT_COLUMNS = (
    "id, report_kind, note_id, chat_message_id, "
    "chat_conversation_id, post_id, comment_id, "
    "reporter_id, reported_user_id, "
    "reason, details, status, created_at, reviewed_at, reviewed_by"
)


class ReportStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["reviewed", "dismissed"]


def public_report(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "report_kind": row["report_kind"],
        "post_id": (
            str(row["post_id"])
            if row.get("post_id") is not None
            else None
        ),
        "comment_id": (
            str(row["comment_id"])
            if row.get("comment_id") is not None
            else None
        ),
        "note_id": (
            str(row["note_id"])
            if row.get("note_id") is not None
            else None
        ),
        "chat_message_id": (
            str(row["chat_message_id"])
            if row.get("chat_message_id") is not None
            else None
        ),
        "chat_conversation_id": (
            str(row["chat_conversation_id"])
            if row.get("chat_conversation_id") is not None
            else None
        ),
        "reporter_id": str(row["reporter_id"]),
        "reported_user_id": str(row["reported_user_id"]),
        "reason": row["reason"],
        "details": row["details"],
        "status": row["status"],
        "created_at": row["created_at"],
        "reviewed_at": row.get("reviewed_at"),
        "reviewed_by": (
            str(row["reviewed_by"])
            if row.get("reviewed_by") is not None
            else None
        ),
    }


@router.get("/access")
def get_admin_access(
    admin=Depends(require_admin),
):
    return {"admin": True}


@router.get("/note-reports")
def list_note_reports(
    status: Literal[
        "pending", "reviewed", "dismissed", "all"
    ] = "pending",
    before_id: int | None = Query(
        None, ge=1, le=MAX_BIGINT
    ),
    limit: int = Query(20, ge=1, le=50),
    admin=Depends(require_admin),
):
    try:
        query = (
            get_supabase()
            .table("note_reports")
            .select(REPORT_COLUMNS)
        )

        if status != "all":
            query = query.eq("status", status)

        if before_id is not None:
            query = query.lt("id", before_id)

        result = (
            query.order("id", desc=True)
            .limit(limit + 1)
            .execute()
        )
    except Exception as error:
        logger.exception("Admin report list failed")

        raise HTTPException(
            status_code=503,
            detail="Could not load reports",
        ) from error

    rows = result.data or []
    page = rows[:limit]

    return {
        "items": [public_report(row) for row in page],
        "next_cursor": (
            str(page[-1]["id"])
            if len(rows) > limit and page
            else None
        ),
    }


@router.get("/note-reports/{report_id}")
def get_note_report(
    report_id: int = Path(..., ge=1, le=MAX_BIGINT),
    admin=Depends(require_admin),
):
    supabase = get_supabase()

    try:
        result = (
            supabase.table("note_reports")
            .select(
                REPORT_COLUMNS
                + ", message_body_snapshot, "
                "message_created_at_snapshot, content_snapshot, "
                "note_body_snapshot, note_created_at_snapshot"
            )
            .eq("id", report_id)
            .limit(1)
            .execute()
        )

        if not result.data:
            raise HTTPException(
                status_code=404,
                detail="Report not found",
            )

        report = result.data[0]
        note = None
        note_evidence_source = None
        chat_message = None
        community_content = None

        if report["report_kind"] == "chat":
            # 신고 당시 서버에 보존한 원문만 조회한다.
            # 대화방의 다른 메시지는 조회하지 않는다.
            chat_message = {
                "id": str(report["chat_message_id"]),
                "conversation_id": str(
                    report["chat_conversation_id"]
                ),
                "sender_id": str(report["reported_user_id"]),
                "body": report["message_body_snapshot"],
                "created_at": report[
                    "message_created_at_snapshot"
                ],
            }

        elif report["report_kind"] == "note":
            snapshot_body = report.get("note_body_snapshot")
            snapshot_time = report.get("note_created_at_snapshot")

            if isinstance(snapshot_body, str) and isinstance(snapshot_time, str):
                # New reports use the immutable evidence, never the current note.
                note = {
                    "id": str(report["note_id"]),
                    "body": snapshot_body,
                    "created_at": snapshot_time,
                }
                note_evidence_source = "report_snapshot"
            elif snapshot_body is None and snapshot_time is None:
                # Older reports lack a snapshot. Label the original record as
                # unverified historical evidence; never imply it was captured at report time.
                note_result = (
                    supabase.table("friend_notes")
                    .select("id, body, created_at")
                    .eq("id", report["note_id"])
                    .eq("sender_id", report["reported_user_id"])
                    .eq("recipient_id", report["reporter_id"])
                    .limit(1)
                    .execute()
                )

                note_evidence_source = "unavailable"
                if note_result.data:
                    row = note_result.data[0]
                    note = {
                        "id": str(row["id"]),
                        "body": row["body"],
                        "created_at": row["created_at"],
                    }
                    note_evidence_source = "legacy_live"
            else:
                raise RuntimeError("Invalid note report snapshot")

        elif report["report_kind"] in ("post", "comment"):
            # 원본이 수정되거나 삭제되어도 신고 당시 내용을 확인한다.
            snapshot = report.get("content_snapshot")

            if not isinstance(snapshot, dict):
                raise RuntimeError(
                    "Invalid community report snapshot"
                )

            community_content = snapshot
        
        else:
            raise RuntimeError("Invalid report kind")

    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Admin report detail failed")

        raise HTTPException(
            status_code=503,
            detail="Could not load report",
        ) from error

    return {
        "report": public_report(report),
        "note": note,
        "note_evidence_source": note_evidence_source,
        "chat_message": chat_message,
        "community_content":community_content,
    }


@router.patch("/note-reports/{report_id}")
def update_note_report(
    body: ReportStatusRequest,
    report_id: int = Path(..., ge=1, le=MAX_BIGINT),
    admin=Depends(require_admin),
):
    try:
        result = get_supabase().rpc(
            "weavemo_review_report",
            {
                "p_admin": int(admin["user_id"]),
                "p_report_id": report_id,
                "p_status": body.status,
            },
        ).execute()
    except Exception as error:
        logger.exception("Admin report review failed")
        raise HTTPException(
            status_code=503,
            detail="Could not update report",
        ) from error

    data = result.data
    if isinstance(data, dict) and isinstance(data.get("error"), str):
        errors = {
            "invalid_request": (400, "Invalid report request"),
            "admin_required": (403, "Admin access required"),
            "not_found": (404, "Report not found"),
            "already_processed": (409, "Report already processed"),
        }
        status_code, detail = errors.get(
            data["error"], (503, "Could not update report")
        )
        raise HTTPException(status_code=status_code, detail=detail)

    report = data.get("report") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or data.get("ok") is not True
        or not isinstance(report, dict)
        or str(report.get("id")) != str(report_id)
        or report.get("status") != body.status
        or not isinstance(report.get("reviewed_at"), str)
    ):
        raise HTTPException(
            status_code=503,
            detail="Invalid report review response",
        )

    try:
        return public_report(report)
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=503,
            detail="Invalid report review response",
        ) from error


# weavemo-backend-mock/routers/admin_notes.py
# 기존 코드 맨 아래에 추가

class ModerationActionRequest(BaseModel):
    action: Literal["warning", "messaging_restriction"]
    reason: str = Field(min_length=1, max_length=1000)
    internal_note: str = Field(default="", max_length=2000)
    duration_days: Literal[1, 3, 7] | None = None


@router.post("/note-reports/{report_id}/moderation")
def apply_note_moderation(
    body: ModerationActionRequest,
    report_id: int = Path(..., ge=1, le=MAX_BIGINT),
    admin=Depends(require_admin),
):
    reason = body.reason.strip()
    internal_note = body.internal_note.strip()

    if not reason:
        raise HTTPException(
            status_code=400,
            detail="A moderation reason is required",
        )

    if (
        body.action == "warning"
        and body.duration_days is not None
    ):
        raise HTTPException(
            status_code=400,
            detail="Warnings must not include a duration",
        )

    if (
        body.action == "messaging_restriction"
        and body.duration_days is None
    ):
        raise HTTPException(
            status_code=400,
            detail="A restriction duration is required",
        )

    try:
        result = get_supabase().rpc(
            "weavemo_apply_note_moderation",
            {
                # 관리자 ID는 요청 본문이 아닌 인증 결과를 사용한다.
                "p_admin": int(admin["user_id"]),
                "p_report_id": report_id,
                "p_action": body.action,
                "p_reason": reason,
                "p_internal_note": internal_note,
                "p_duration_days": body.duration_days,
            },
        ).execute()
    except Exception as error:
        logger.exception("Applying note moderation failed")

        raise HTTPException(
            status_code=503,
            detail="Could not confirm moderation result",
        ) from error

    data = result.data

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=503,
            detail="Invalid moderation response",
        )

    errors = {
        "invalid_request": (
            400,
            "Invalid moderation request",
        ),
        "not_found": (
            404,
            "Report not found",
        ),
        "admin_required": (
            403,
            "Admin access required",
        ),
        "self_action_not_allowed": (
            403,
            "Cannot apply moderation to yourself",
        ),
        "report_changed": (
            409,
            "Report changed; refresh before continuing",
        ),
        "already_processed": (
            409,
            "Report already processed",
        ),
    }

    error_code = data.get("error")

    if error_code:
        status_code, detail = errors.get(
            error_code,
            (503, "Could not confirm moderation result"),
        )

        raise HTTPException(
            status_code=status_code,
            detail=detail,
        )

    action_id = data.get("id")

    valid_id = (
        isinstance(action_id, str)
        and action_id.isascii()
        and action_id.isdecimal()
        and len(action_id) <= 19
        and 0 < int(action_id) <= MAX_BIGINT
    )

    if (
        not valid_id
        or data.get("applied") is not True
        or data.get("report_id") != str(report_id)
        or data.get("action") != body.action
        or not isinstance(data.get("target_user_id"), str)
        or (
            body.action == "messaging_restriction"
            and not isinstance(data.get("expires_at"), str)
        )
        or (
            body.action == "warning"
            and data.get("expires_at") is not None
        )
    ):
        raise HTTPException(
            status_code=503,
            detail="Invalid moderation response",
        )

    return {
        "id": action_id,
        "report_id": data["report_id"],
        "target_user_id": data["target_user_id"],
        "action": data["action"],
        "expires_at": data.get("expires_at"),
        "applied": True,
    }
# weavemo-backend-mock/routers/admin_notes.py
# 기존 코드 맨 아래에 추가

class RevokeModerationRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


@router.post("/moderation-actions/{action_id}/revoke")
def revoke_moderation_action(
    body: RevokeModerationRequest,
    action_id: int = Path(..., ge=1, le=MAX_BIGINT),
    admin=Depends(require_admin),
):
    reason = body.reason.strip()

    if not reason:
        raise HTTPException(
            status_code=400,
            detail="A revocation reason is required",
        )

    try:
        result = get_supabase().rpc(
            "weavemo_revoke_moderation_action",
            {
                "p_admin": int(admin["user_id"]),
                "p_action_id": action_id,
                "p_reason": reason,
            },
        ).execute()
    except Exception as error:
        logger.exception("Revoking moderation action failed")

        raise HTTPException(
            status_code=503,
            detail="Could not confirm revocation result",
        ) from error

    data = result.data

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=503,
            detail="Invalid revocation response",
        )

    errors = {
        "invalid_request": (400, "Invalid revocation request"),
        "not_found": (404, "Moderation action not found"),
        "admin_required": (403, "Admin access required"),
        "action_changed": (409, "Moderation action changed"),
        "not_a_restriction": (400, "This action is not a restriction"),
    }

    error_code = data.get("error")

    if error_code:
        status_code, detail = errors.get(
            error_code,
            (503, "Could not confirm revocation result"),
        )

        raise HTTPException(
            status_code=status_code,
            detail=detail,
        )

    if (
        data.get("id") != str(action_id)
        or data.get("revoked") is not True
        or not isinstance(data.get("revoked_at"), str)
    ):
        raise HTTPException(
            status_code=503,
            detail="Invalid revocation response",
        )

    return {
        "id": str(action_id),
        "revoked": True,
        "revoked_at": data["revoked_at"],
    }
# weavemo-backend-mock/routers/admin_notes.py
# 기존 코드 맨 아래에 추가

@router.get("/note-reports/{report_id}/moderation-actions")
def get_report_moderation_actions(
    report_id: int = Path(..., ge=1, le=MAX_BIGINT),
    admin=Depends(require_admin),
):
    supabase = get_supabase()

    try:
        report = (
            supabase.table("note_reports")
            .select("id")
            .eq("id", report_id)
            .limit(1)
            .execute()
        )

        if not report.data:
            raise HTTPException(
                status_code=404,
                detail="Report not found",
            )

        result = (
            supabase.table("moderation_actions")
            .select(
                "id, report_id, target_user_id, admin_user_id, "
                "action, reason, internal_note, created_at, "
                "expires_at, revoked_at, revoked_by, revoke_reason"
            )
            .eq("report_id", report_id)
            .order("id", desc=True)
            .execute()
        )
    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Moderation history lookup failed")

        raise HTTPException(
            status_code=503,
            detail="Could not load moderation history",
        ) from error

    items = []

    for row in result.data or []:
        items.append({
            "id": str(row["id"]),
            "report_id": str(row["report_id"]),
            "target_user_id": str(row["target_user_id"]),
            "admin_user_id": str(row["admin_user_id"]),
            "action": row["action"],
            "reason": row["reason"],
            "internal_note": row["internal_note"],
            "created_at": row["created_at"],
            "expires_at": row.get("expires_at"),
            "revoked_at": row.get("revoked_at"),
            "revoked_by": (
                str(row["revoked_by"])
                if row.get("revoked_by") is not None
                else None
            ),
            "revoke_reason": row.get("revoke_reason"),
        })

    return {"items": items}
# weavemo-backend-mock/routers/admin_notes.py
# 기존 코드 맨 아래에 추가

@router.get("/note-report-counts")
def get_note_report_counts(
    admin=Depends(require_admin),
):
    try:
        result = (
            get_supabase()
            .table("note_reports")
            .select("id", count="exact", head=True)
            .eq("status", "pending")
            .execute()
        )

        if result.count is None:
            raise RuntimeError("Report count was not returned")

    except Exception as error:
        logger.exception("Pending report count lookup failed")

        raise HTTPException(
            status_code=503,
            detail="Could not load pending report count",
        ) from error

    return {"pending_count": result.count}
