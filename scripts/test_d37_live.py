# scripts/test_d37_live.py

import sys
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from supabase import create_client, ClientOptions
from config.settings import settings
from db.database import get_supabase
from main import app


def main():
    db = get_supabase()
    run = uuid4().hex[:12]
    auth_ids = []
    ids = []
    passed = 0

    def check(label, actual, expected):
        nonlocal passed
        if actual != expected:
            raise AssertionError(
                f"{label}: expected {expected}, got {actual}"
            )
        passed += 1
        print(f"PASS {label}", flush=True)

    def create_user(index):
        email = f"d37-{run}-{index}@example.com"
        password = uuid4().hex + "Aa1!"

        auth = db.auth.admin.create_user({
            "email": email,
            "password": password,
            "email_confirm": True,
        }).user

        aid = str(auth.id)
        auth_ids.append(aid)

        rows = db.table("users").select("id").eq(
            "auth_uid", aid
        ).execute().data

        if not rows:
            rows = db.table("users").insert({
                "auth_uid": aid,
                "email": email,
                "nickname": f"d37-{run}-{index}",
            }).execute().data

        uid = rows[0]["id"]
        ids.append(uid)

        # Separate client: never replace the service client's session.
        login = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SERVICE_ROLE_KEY,
            options=ClientOptions(
                auto_refresh_token=False,
                persist_session=False,
            ),
        )

        session = login.auth.sign_in_with_password({
            "email": email,
            "password": password,
        }).session

        if not session or not session.access_token:
            raise RuntimeError("Temporary user login failed")

        return uid, {
            "Authorization": f"Bearer {session.access_token}"
        }

    def friend(actor, target, action):
        db.rpc("weavemo_friend_action", {
            "p_actor": actor,
            "p_target": target,
            "p_action": action,
        }).execute()

    def block(actor, target, action):
        db.rpc("weavemo_block_action", {
            "p_actor": actor,
            "p_target": target,
            "p_action": action,
        }).execute()

    def snapshot(uid):
        return db.table("decor_cabins").select("*").eq(
            "user_id", uid
        ).execute().data

    try:
        owner, oh = create_user(1)
        visitor, vh = create_user(2)

        now = datetime.now(timezone.utc).isoformat()

        destinations = db.table(
            "adventure_available_destinations"
        ).select("destination_key").eq(
            "enabled", True
        ).limit(1).execute().data

        if not destinations:
            raise RuntimeError("No enabled destination")

        destination = destinations[0]["destination_key"]

        db.table("adventure_arrivals").insert({
            "user_id": owner,
            "region": 1,
            "destination_key": destination,
            "due_at": now,
            "discovered_at": now,
            "decision": "settled",
            "decided_at": now,
        }).execute()

        decor = {
            "version": 2,
            "destination": destination,
            "surfaces": [],
            "furniture": [],
            "unlockedZones": ["zone-1"],
        }

        db.table("decor_cabins").insert({
            "user_id": owner,
            "destination": destination,
            "state": decor,
        }).execute()

        before = snapshot(owner)

        with TestClient(app) as api:
            url = f"/sanctuary/visit/{owner}"
            settings_url = "/sanctuary/settings"

            check(
                "unauthenticated access denied",
                api.get(url).status_code in (401, 403),
                True,
            )

            r = api.get(settings_url, headers=oh)
            check("authenticated settings", r.status_code, 200)
            check("default private", r.json()["allow_friends"], False)

            check(
                "private sanctuary denied",
                api.get(url, headers=vh).status_code, 404,
            )

            r = api.put(
                settings_url,
                headers=oh,
                json={"allow_friends": True},
            )
            check("owner enables visits", r.status_code, 200)

            check(
                "stranger denied",
                api.get(url, headers=vh).status_code, 404,
            )

            friend(visitor, owner, "request")

            check(
                "pending friend denied",
                api.get(url, headers=vh).status_code, 404,
            )

            friend(owner, visitor, "accept")

            r = api.get(url, headers=vh)
            check("accepted friend visit", r.status_code, 200)
            check("correct owner", r.json()["owner_id"], str(owner))
            check("correct destination", r.json()["destination"], destination)
            check("saved decor returned", r.json()["decor_state"], decor)
            check(
                "private response cache",
                r.headers.get("cache-control"),
                "private, no-store",
            )

            check(
                "self visit denied",
                api.get(url, headers=oh).status_code, 404,
            )

            check(
                "visitor cannot write",
                api.put(url, headers=vh, json=decor).status_code,
                405,
            )

            r = api.put(
                settings_url,
                headers=vh,
                json={"allow_friends": False, "user_id": owner},
            )
            check("visitor settings update", r.status_code, 200)

            check(
                "owner settings unaffected",
                api.get(settings_url, headers=oh).json()["allow_friends"],
                True,
            )

            api.put(
                settings_url,
                headers=oh,
                json={"allow_friends": False},
            ).raise_for_status()

            check(
                "permission revoked",
                api.get(url, headers=vh).status_code, 404,
            )

            api.put(
                settings_url,
                headers=oh,
                json={"allow_friends": True},
            ).raise_for_status()

            check(
                "permission restored",
                api.get(url, headers=vh).status_code, 200,
            )

            friend(owner, visitor, "remove")

            check(
                "unfriend denies visit",
                api.get(url, headers=vh).status_code, 404,
            )

            friend(visitor, owner, "request")
            friend(owner, visitor, "accept")

            block(owner, visitor, "block")

            check(
                "owner block denies visit",
                api.get(url, headers=vh).status_code, 404,
            )

            block(owner, visitor, "unblock")

            check(
                "unblock does not restore friendship",
                api.get(url, headers=vh).status_code, 404,
            )

            friend(visitor, owner, "request")
            friend(owner, visitor, "accept")

            block(visitor, owner, "block")

            check(
                "visitor block denies visit",
                api.get(url, headers=vh).status_code, 404,
            )

            check("owner decor unchanged", snapshot(owner), before)

    finally:
        errors = []

        for uid in reversed(ids):
            for table in (
                "sanctuary_visit_settings",
                "decor_cabins",
                "adventure_arrivals",
            ):
                try:
                    db.table(table).delete().eq(
                        "user_id", uid
                    ).execute()
                except Exception as exc:
                    errors.append((table, uid, type(exc).__name__))

        for aid in reversed(auth_ids):
            try:
                db.table("users").delete().eq(
                    "auth_uid", aid
                ).execute()
                db.auth.admin.delete_user(aid)

                rows = db.table("users").select("id").eq(
                    "auth_uid", aid
                ).execute().data

                if rows:
                    errors.append(("remaining profile", aid))

            except Exception as exc:
                errors.append(("cleanup", aid, type(exc).__name__))

        if errors:
            raise RuntimeError(f"CLEANUP INCOMPLETE: {errors}")

        print(
            "CLEANUP: profiles removed; auth delete requests succeeded",
            flush=True,
        )

    print(f"D37 LIVE CHECKS PASSED: {passed}", flush=True)


if __name__ == "__main__":
    if "--confirm-live" not in sys.argv:
        raise SystemExit(
            "Use --confirm-live to create temporary live accounts."
        )

    main()
