# tests/test_d45_mystery_game.py
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from db.database import get_supabase
from dependencies.auth import get_current_user
from dependencies.admin import require_admin
from routers.daily_mystery import router


class FakeDB:
    def __init__(self):
        self.calls = []
        self.reply = {"ok": True, "enabled": True, "phase": "ready",
                      "targets": [{"id":"key","ko":"열쇠","en":"Key"}]}
        self.error = False

    def rpc(self, name, params):
        self.calls.append((name, params))
        if self.error:
            raise RuntimeError("sensitive upstream error")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.reply))


class TestMysteryGame(TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.user = {"user_id": 7}
        self.admin = False
        app = FastAPI()
        app.include_router(router, prefix="/daily-mystery")
        app.dependency_overrides[get_supabase] = lambda: self.db
        app.dependency_overrides[get_current_user] = self.auth
        app.dependency_overrides[require_admin] = self.auth_admin
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def auth(self):
        if self.user is None:
            raise HTTPException(401)
        return self.user

    def auth_admin(self):
        if not self.admin:
            raise HTTPException(403)
        return self.auth()

    def game(self, **kw):
        return self.client.post("/daily-mystery/game", json={"tz_offset_min": -420, **kw})

    def test_status_only_verified_actor(self):
        r = self.game(action="status")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "private, no-store")
        self.assertEqual(self.db.calls, [("d45_mystery_play_v2", {
            "p_user_id":7,"p_tz_offset_min":-420,"p_action":"status","p_local_date":None,
            "p_attempt":None,"p_x":None,"p_y":None})])

    def test_identified_attempt_and_day_forwarded(self):
        r = self.game(action="find", local_date="2026-12-19", attempt=2, x=1234,y=4567)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.db.calls[-1][1]["p_attempt"], 2)
        self.assertEqual(self.db.calls[-1][1]["p_local_date"], "2026-12-19")

    def test_start_requires_day_without_coordinates(self):
        self.assertEqual(self.game(action="start", local_date="2026-12-19").status_code,200)
        self.assertEqual(self.game(action="start").status_code,422)
        self.assertEqual(self.game(action="start",local_date="2026-12-19",x=3).status_code,422)

    def test_invalid_request_and_actor_spoof(self):
        for payload in [
            {"action":"find","attempt":1,"x":2,"y":2},
            {"action":"find","local_date":"2026-12-19","attempt":1,"x":10001,"y":0},
            {"action":"find","local_date":"2026-12-19","attempt":True,"x":1,"y":1},
            {"action":"status","local_date":"2026-12-19"},
            {"action":"status","user_id":8},
            {"action":"status","solved":True},
            {"action":"complete"},
            {"action":"status","tz_offset_min":841},
        ]:
            self.assertEqual(self.game(**payload).status_code,422)
        self.assertEqual(self.db.calls,[])

    def test_unauthenticated(self):
        self.user=None
        self.assertEqual(self.game(action="status").status_code,401)
        self.assertEqual(self.db.calls,[])

    def test_response_cannot_leak_target_coordinates(self):
        self.db.reply["targets"][0]["x1"]=4
        self.assertEqual(self.game(action="status").status_code,503)

    def test_unknown_mission_fields_rejected(self):
        self.db.reply["mission"]={"user_id":7}
        self.assertEqual(self.game(action="status").status_code,503)

    def test_rpc_failure_generic(self):
        self.db.error=True
        r=self.game(action="status")
        self.assertEqual(r.status_code,503)
        self.assertNotIn("sensitive",r.text)

    def test_admin_read_and_write_denied(self):
        self.assertEqual(self.client.get("/daily-mystery/admin/game").status_code,403)
        self.assertEqual(self.client.put("/daily-mystery/admin/game",json={
            "version":1,"four_seconds":180,"five_seconds":240,"retry_minutes":180,
        }).status_code,403)
        self.assertEqual(self.db.calls,[])

    def test_admin_update_is_versioned_no_activation(self):
        self.admin=True
        data={"version":1,"four_seconds":180,"five_seconds":240,"retry_minutes":180}
        self.assertEqual(self.client.put("/daily-mystery/admin/game",json={**data,"enabled":True}).status_code,422)
        self.assertEqual(self.client.put("/daily-mystery/admin/game",json={**data,"four_seconds":300}).status_code,422)
        self.assertEqual(self.client.put("/daily-mystery/admin/game",json=data).status_code,200)
        self.assertEqual(self.db.calls[-1],("d45_mystery_admin_save_v1",{
            "p_admin_id":7,"p_expected":1,"p_four":180,"p_five":240,"p_retry":180}))

    def test_sql_installs_disabled_and_gate_precedes_wallet(self):
        sql=(Path(__file__).resolve().parents[1]/"sql/D45-02C-mystery-game.sql").read_text(encoding="utf-8")
        self.assertIn("enabled boolean NOT NULL DEFAULT false",sql)
        self.assertIn("30 reviewed scenes required",sql)
        self.assertIn("jsonb_array_length(targets)=CASE WHEN mod(slot,2)=1 THEN 4 ELSE 5 END",sql)
        self.assertNotIn("three_seconds",sql)
        start=sql.index("CREATE OR REPLACE FUNCTION public.d26_complete_photo")
        func=sql[start:sql.index("END $function$",start)]
        self.assertLess(func.index("puzzle_required"),func.index("INSERT INTO public.user_token_wallets"))
        self.assertIn("d45_photo_guard BEFORE INSERT OR UPDATE OF completed_at",sql)
        self.assertIn("g.phase='solved'",sql)

    def test_sql_day_attempt_deadline_and_no_coordinates_in_projection(self):
        sql=(Path(__file__).resolve().parents[1]/"sql/D45-02C-mystery-game.sql").read_text(encoding="utf-8")
        self.assertIn("p_local_date=v_date AND g.phase='active' AND g.attempt=p_attempt",sql)
        self.assertIn("v_now>=g.deadline",sql)
        self.assertIn("retry_at=g.deadline+make_interval(mins=>g.retry_minutes)",sql)
        self.assertIn("found='{}',deadline=v_now+make_interval(secs=>seconds)",sql)
        self.assertIn("jsonb_build_object('id',t->>'id','ko',t->>'ko','en',t->>'en')",sql)

    def test_scene_bank_exact_30_alternating_and_unique(self):
        import json
        import re
        sql=(Path(__file__).resolve().parents[1]/"sql/D45-02C-mystery-game.sql").read_text(encoding="utf-8")
        bank=re.search(r"INSERT INTO public.d45_mystery_scenes\(slot,scene_key,image_path,targets\) VALUES\n(.*?);",sql,re.S)
        self.assertIsNotNone(bank)
        rows=re.findall(r"\((\d+),'([^']+)','([^']+)','(\[.*?\])'::jsonb\)",bank.group(1))
        self.assertEqual(len(rows),30)
        self.assertEqual([int(r[0]) for r in rows],list(range(1,31)))
        self.assertEqual(len({r[1] for r in rows}),30)
        self.assertEqual(len({r[2] for r in rows}),30)
        count=0
        for slot,key,path,body in rows:
            self.assertEqual(path,f"/mystery-scenes/garden-{int(slot):03d}.webp")
            targets=json.loads(body)
            self.assertEqual(len(targets),4 if int(slot)%2 else 5)
            self.assertEqual(len({t["id"] for t in targets}),len(targets))
            count+=len(targets)
            for i,t in enumerate(targets):
                self.assertEqual(set(t),{"id","ko","en","x1","y1","x2","y2"})
                self.assertTrue(0<=t["x1"]<t["x2"]<=10000)
                self.assertTrue(0<=t["y1"]<t["y2"]<=10000)
                self.assertTrue(100<=t["x2"]-t["x1"]<=1600)
                self.assertTrue(100<=t["y2"]-t["y1"]<=1600)
                for other in targets[i+1:]:
                    self.assertTrue(t["x2"]<other["x1"] or other["x2"]<t["x1"] or t["y2"]<other["y1"] or other["y2"]<t["y1"])
        self.assertEqual(count,135)

    def test_v2_penalty_contract_and_no_client_authority(self):
        self.db.reply.update(wrong_seconds=5,penalty_applied=5)
        self.assertEqual(self.game(action="find",local_date="2026-12-19",attempt=1,x=0,y=0).status_code,200)
        self.assertEqual(self.db.calls[-1][0],"d45_mystery_play_v2")
        self.assertEqual(self.game(action="status",penalty_applied=0).status_code,422)
        self.db.reply["penalty_applied"]=10
        self.assertEqual(self.game(action="status").status_code,503)
        self.db.reply["penalty_applied"]=True
        self.assertEqual(self.game(action="status").status_code,503)

    def test_migration_preserves_old_contract_and_snapshots(self):
        sql=(Path(__file__).resolve().parents[1]/"sql/D45-03-mystery-memories.sql").read_text(encoding="utf-8")
        self.assertIn("wrong_seconds integer NOT NULL DEFAULT 0",sql)
        self.assertIn("four_seconds=90,five_seconds=120",sql)
        self.assertIn("deadline=greatest(v_now,g.deadline-make_interval(secs=>v_penalty))",sql)
        self.assertIn("ELSIF NOT (v_hit=ANY(g.found))",sql)
        self.assertIn("found=array_append(d45_mystery_games.found,v_hit)",sql)
        self.assertIn("- 'wrong_seconds' - 'penalty_applied'",sql)
        self.assertIn("EXCEPTION WHEN SQLSTATE 'ZX450' THEN NULL",sql)
        self.assertNotIn("INSERT INTO public.token_transactions",sql)
