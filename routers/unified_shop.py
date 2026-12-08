# routers/unified_shop.py

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from db.database import get_supabase
from dependencies.auth import get_current_user

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_SAFE_INTEGER = 9007199254740991

PRODUCT_FIELDS = (
    "key,category,subcategory,name_ko,name_en,"
    "description_ko,description_en,image_key,"
    "token_price,care_item_key,reward_item_id,"
    "destination,ownership_type,max_quantity,"
    "is_giftable,is_special,is_enabled,"
    "available_from,available_until,sort_order,"
    "config_version"
)


class ShopPurchaseRequest(BaseModel):
    product_key: str = Field(
        min_length=1,
        max_length=100,
        pattern=r"^[a-z][a-z0-9_]*$",
    )
    quantity: int = Field(
        default=1,
        strict=True,
        ge=1,
        le=99,
    )
    request_id: UUID


def read_rows(query):
    rows = []
    offset = 0
    page_size = 500

    while True:
        page = query.range(
            offset, offset + page_size - 1
        ).execute().data or []

        rows.extend(page)

        if len(page) < page_size:
            return rows

        offset += page_size


def safe_quantity(value):
    if type(value) is not int:
        raise ValueError("Invalid quantity")

    if not 0 <= value <= MAX_SAFE_INTEGER:
        raise ValueError("Invalid quantity")

    return value


def available_now(product, now):
    if not product.get("is_enabled"):
        return False

    start = product.get("available_from")
    end = product.get("available_until")

    if start:
        start = datetime.fromisoformat(
            start.replace("Z", "+00:00")
        )
        if now < start:
            return False

    if end:
        end = datetime.fromisoformat(
            end.replace("Z", "+00:00")
        )
        if now >= end:
            return False

    return True


@router.get("/catalog")
def get_catalog(
    response: Response,
    current_user=Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"

    supabase = get_supabase()
    user_id = current_user["user_id"]
    auth_uid = current_user["auth_uid"]

    try:
        products = read_rows(
            supabase.table("shop_products")
            .select(PRODUCT_FIELDS)
            .eq("is_enabled", True)
            .order("sort_order")
            .order("key")
        )

        care_rows = read_rows(
            supabase.table("user_companion_inventory")
            .select("item_key,quantity")
            .eq("user_id", user_id)
            .order("item_key")
        )

        decor_rows = read_rows(
            supabase.table("user_decor_inventory")
            .select("product_key,quantity")
            .eq("user_id", user_id)
            .order("product_key")
        )

        reward_rows = read_rows(
            supabase.table("user_reward_inventory")
            .select("reward_item_id")
            .eq("user_id", auth_uid)
            .order("reward_item_id")
        )

        wallets = (
            supabase.table("user_token_wallets")
            .select("balance")
            .eq("user_id", user_id)
            .limit(1)
            .execute().data or []
        )

        balance = safe_quantity(
            wallets[0]["balance"] if wallets else 0
        )

        care_owned = {
            row["item_key"]: safe_quantity(row["quantity"])
            for row in care_rows
        }

        decor_owned = {
            row["product_key"]: safe_quantity(row["quantity"])
            for row in decor_rows
        }

        reward_owned = {
            row["reward_item_id"]
            for row in reward_rows
        }

        now = datetime.now(timezone.utc)
        items = []

        for product in products:
            if not available_now(product, now):
                continue

            category = product["category"]

            if category == "care":
                owned = care_owned.get(
                    product["care_item_key"], 0
                )

            elif category == "theme":
                owned = int(
                    product["reward_item_id"] in reward_owned
                )

            elif category == "decor":
                owned = decor_owned.get(product["key"], 0)

            else:
                continue

            item = dict(product)
            item["owned_quantity"] = owned

            # Gift purchasing is not enabled yet.
            item["is_giftable"] = False

            items.append(item)

        return {
            "token_balance": balance,
            "items": items,
        }

    except Exception as error:
        logger.exception("Unified shop catalog failed")
        raise HTTPException(
            status_code=503,
            detail="Shop unavailable",
        ) from error


@router.post("/orders")
def purchase_product(
    body: ShopPurchaseRequest,
    response: Response,
    current_user=Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"

    try:
        result = get_supabase().rpc(
            "buy_shop_product_v1",
            {
                "p_user_id": current_user["user_id"],
                "p_product_key": body.product_key,
                "p_quantity": body.quantity,
                "p_request_id": str(body.request_id),
            },
        ).execute()

        data = result.data

        if not isinstance(data, dict):
            raise ValueError("Invalid purchase response")

        if data.get("ok") is True:
            safe_quantity(data.get("token_balance"))
            safe_quantity(data.get("owned_quantity"))
            safe_quantity(data.get("tokens_spent"))
            return data

    except Exception as error:
        logger.exception("Unified shop purchase failed")
        raise HTTPException(
            status_code=503,
            detail="Purchase unavailable",
        ) from error

    reason = data.get("error")

    status_codes = {
        "invalid_request": 422,
        "user_not_found": 404,
        "item_not_found": 404,
        "item_unavailable": 409,
        "request_conflict": 409,
        "insufficient_tokens": 409,
        "already_owned": 409,
        "quantity_limit": 422,
        "use_companion_purchase": 409,
    }

    if not isinstance(reason, str):
        reason = "purchase_unavailable"

    raise HTTPException(
        status_code=status_codes.get(reason, 503),
        detail={**data, "reason": reason},
    )


@router.get("/decor-inventory")
def get_decor_inventory(
    response: Response,
    current_user=Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"

    try:
        rows = read_rows(
            get_supabase()
            .table("user_decor_inventory")
            .select(
                "product_key,quantity,"
                "shop_products("
                "key,name_ko,name_en,image_key,"
                "subcategory,destination,metadata"
                ")"
            )
            .eq("user_id", current_user["user_id"])
            .gt("quantity", 0)
            .order("product_key")
        )

        items = []

        for row in rows:
            product = row.get("shop_products")

            if not isinstance(product, dict):
                raise ValueError("Invalid inventory product")

            items.append({
                **product,
                "quantity": safe_quantity(row["quantity"]),
            })

        return {"items": items}

    except Exception as error:
        logger.exception("Decoration inventory load failed")
        raise HTTPException(
            status_code=503,
            detail="Inventory unavailable",
        ) from error