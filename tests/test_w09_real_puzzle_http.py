# tests/test_w09_real_puzzle_http.py
"""Exercise the real Node puzzle engine through the V2 FastAPI router.

The HTTP transport is FastAPI TestClient and the DB RPC dependency is mocked.
There are no live database calls, activation changes or production credentials.
"""
import json
import os
import subprocess
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import adventure as adventure
from services import adventure_puzzle


def solve_jugs(variant):
    """Find independent legal move sequences for the three first-gate variants."""
    caps, goal = (
        ((3, 5), None),
        ((3, 5, 8), (2, 2, 0)),
        ((4, 7, 9), (3, 3, 0)),
    )[variant]
    start = tuple(0 for _ in caps)
    queue = deque([(start, [])])
    visited = {start}
    while queue:
        state, moves = queue.popleft()
        if (4 in state if goal is None else state == goal):
            return moves
        candidates = []
        for i, cap in enumerate(caps):
            filled = list(state)
            filled[i] = cap
            candidates.append((tuple(filled), f"jf_{i}"))
            emptied = list(state)
            emptied[i] = 0
            candidates.append((tuple(emptied), f"je_{i}"))
            for j in range(len(caps)):
                if i == j:
                    continue
                poured = list(state)
                amount = min(state[i], caps[j] - state[j])
                poured[i] -= amount
                poured[j] += amount
                candidates.append((tuple(poured), f"jp_{i}_{j}"))
        for following, action in candidates:
            if following not in visited:
                visited.add(following)
                queue.append((following, moves + [action]))
    raise AssertionError(f"No legal solution for first-gate variant {variant}")


class RealPuzzleBankTests(unittest.TestCase):
    def test_all_120_variants_render_and_reject_invalid_input(self):
        # The production runner also supports a JSON array. One process
        # keeps the full bank regression fast while using the real engine.
        requests = []
        cases = []
        for region in range(1, 9):
            for gate in range(1, 6):
                for variant in range(3):
                    base = {
                        "region": region, "gate": gate, "variant": variant,
                        "moves": [],
                    }
                    cases.append((region, gate, variant))
                    requests.extend([
                        dict(base, operation="read", lang="ko"),
                        dict(base, operation="read", lang="en"),
                        dict(base, operation="submit", lang="ko", answer="__INVALID_ANSWER__"),
                        dict(base, operation="move", lang="en", move="__INVALID_ACTION__"),
                    ])
        result = subprocess.run(
            [os.getenv("WEAVEMO_NODE_BINARY", "node"), str(adventure_puzzle.RUNNER)],
            input=json.dumps(requests).encode(),
            capture_output=True,
            timeout=60,
            check=True,
        )
        results = json.loads(result.stdout)
        self.assertEqual(len(results), 480)
        for index, case in enumerate(cases):
            with self.subTest(region=case[0], gate=case[1], variant=case[2]):
                ko, en, wrong, invalid = results[index * 4:index * 4 + 4]
                for rendered in (ko, en):
                    self.assertTrue(rendered["title"])
                    self.assertTrue(rendered["instruction"])
                    # Use the same inert HTML-to-React parser as production.
                    parser = adventure_puzzle.BoardParser()
                    parser.feed(rendered["board"])
                    parser.close()
                    self.assertFalse(parser.stack)
                    self.assertTrue(parser.nodes)
                self.assertIs(wrong["correct"], False)
                self.assertIs(invalid["invalid"], True)


class RealPuzzleHttpTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.journey = str(uuid4())
        self.path = f"/adventure/v2/journeys/{self.journey}/gates/1/1/puzzle"
        self.app = FastAPI()
        self.app.include_router(adventure.router, prefix="/adventure")
        self.app.dependency_overrides[adventure.get_supabase] = lambda: self.db
        self.app.dependency_overrides[adventure.get_current_user] = lambda: {"user_id": 42}
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.app.dependency_overrides.clear()

    def gate(self, attempt, moves=None, status="playing", revision=0):
        return {
            "error": None, "retryReady": False, "limitSeconds": 360,
            "changed": True, "now": "2026-12-13T12:00:00+00:00",
            "row": {
                "journey_id": self.journey,
                "region": 1, "gate": 1, "status": status,
                "attempt_count": attempt, "revision": revision,
                "moves": list(moves or []),
                "deadline_at": "2026-12-13T12:06:00+00:00",
                "completed_at": "2026-12-13T12:01:00+00:00" if status == "completed" else None,
                "cooldown_until": "2026-12-13T20:00:00+00:00" if status == "cooldown" else None,
                "verified_at": "2026-12-13T12:01:00+00:00" if status == "completed" else None,
            },
        }

    def replies(self, *values):
        self.db.reset_mock()
        self.db.rpc.return_value.execute.side_effect = [
            SimpleNamespace(data=value) for value in values
        ]

    def submit(self, attempt, correct):
        moves = solve_jugs((attempt - 1) % 3) if correct else []
        revision = len(moves)
        end_status = "completed" if correct else "cooldown"
        self.replies(
            self.gate(attempt, moves, revision=revision),
            self.gate(attempt, status=end_status, revision=revision + 1),
        )
        response = self.client.post(self.path + "?lang=en", json={
            "operation": "submit", "attempt": attempt,
            "revision": revision, "answer": "",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], end_status)
        self.assertEqual(self.db.rpc.call_count, 2)
        name, params = self.db.rpc.call_args.args
        self.assertEqual(name, "world_journey_gate_v2")
        self.assertEqual(params["p_user_id"], 42)
        self.assertEqual(params["p_journey_id"], self.journey)
        self.assertEqual(params["p_attempt"], attempt)
        self.assertEqual(params["p_revision"], revision)
        self.assertIs(params["p_correct"], correct)

    def test_actual_correct_and_wrong_verdicts_all_retry_variants(self):
        # Attempt 4 repeats the original puzzle; exercise wraparound too.
        for attempt in (1, 2, 3, 4):
            for correct in (False, True):
                with self.subTest(attempt=attempt, correct=correct):
                    self.submit(attempt, correct)

    def test_real_puzzle_read_retry_rotation(self):
        instructions = []
        for attempt in (1, 2, 3, 4):
            self.replies(self.gate(attempt))
            response = self.client.get(self.path + "?lang=en")
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertEqual(data["attemptCount"], attempt)
            self.assertTrue(data["puzzle"]["board"])
            self.assertNotIn("correct", data["puzzle"])
            instructions.append(data["puzzle"]["instruction"])
        self.assertEqual(len(set(instructions[:3])), 3)
        self.assertEqual(instructions[0], instructions[3])

    def test_client_supplied_verdict_is_rejected(self):
        self.replies()
        response = self.client.post(self.path, json={
            "operation": "submit", "attempt": 1, "revision": 0,
            "answer": "", "correct": True,
        })
        self.assertEqual(response.status_code, 422)
        self.db.rpc.assert_not_called()

    def test_invalid_move_never_reaches_mutating_rpc(self):
        self.replies(self.gate(1))
        response = self.client.post(self.path, json={
            "operation": "move", "attempt": 1, "revision": 0,
            "move": "__INVALID_ACTION__",
        })
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.db.rpc.call_count, 1)
        self.assertEqual(self.db.rpc.call_args.args[1]["p_operation"], "read")

    def test_stale_attempt_never_reaches_mutating_rpc(self):
        self.replies(self.gate(2, revision=7))
        response = self.client.post(self.path, json={
            "operation": "submit", "attempt": 1, "revision": 0, "answer": "",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["conflict"], "stale")
        self.assertEqual(self.db.rpc.call_count, 1)
