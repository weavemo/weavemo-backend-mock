# tests/test_adventure_checkpoints.py
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from routers.adventure import settle_journey


class MockQuery:
    def __init__(self, db, name):
        self.db = db
        self.name = name
        self.filters = []
        self.changes = None

    def select(self, *args):
        return self

    def eq(self, key, value):
        self.filters.append((key, "eq", value))
        return self

    def gt(self, key, value):
        self.filters.append((key, "gt", value))
        return self

    def lte(self, key, value):
        self.filters.append((key, "lte", value))
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, *args):
        return self

    def update(self, changes):
        self.changes = changes
        return self

    def execute(self):
        rows = self.db.tables[self.name]
        matched = []

        for row in rows:
            valid = True
            for key, operator, value in self.filters:
                current = row.get(key)
                if operator == "eq" and current != value:
                    valid = False
                elif operator == "gt" and not (current > value):
                    valid = False
                elif operator == "lte" and not (current <= value):
                    valid = False
            if valid:
                matched.append(row)

        if self.changes is not None:
            for row in matched:
                row.update(deepcopy(self.changes))

        return SimpleNamespace(data=deepcopy(matched))


class MockDB:
    def __init__(self, journey, moods):
        self.tables = {
            "adventure_journeys": [journey],
            "adventure_puzzle_progress": [],
            "adventure_travel_permissions": [
                {"user_id": 1, "region": 1, "allowed_distance": 3.0}
            ],
            "moods": moods,
        }

    def table(self, name):
        return MockQuery(self, name)


class JourneyCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 11, 23, tzinfo=timezone.utc)
        self.day = timedelta(days=1)
        self.mood = {
            "id": 10, "user_id": 1,
            "main_valence": 0, "energy": 3,
            "recorded_at": self.start.isoformat(),
        }
        self.db = MockDB({
            "user_id": 1, "region": 1,
            "distance": 0.0, "energy": 3,
            "last_mood_id": 10,
            "started_at": self.start.isoformat(),
            "updated_at": self.start.isoformat(),
            "travel_cursor_at": self.start.isoformat(),
        }, [self.mood])

        mock = patch(
            "routers.adventure.latest_mood",
            return_value=self.mood
        )
        mock.start()
        self.addCleanup(mock.stop)

    def at(self, days=0, hours=0):
        return self.start + timedelta(days=days, hours=hours)

    def distance(self, days=0, hours=0):
        return settle_journey(
            self.db, 1, self.at(days, hours)
        )["distance"]

    def complete_gate(self, gate, days):
        ts = self.at(days).isoformat()
        self.db.tables["adventure_puzzle_progress"].append({
            "user_id": 1, "region": 1,
            "gate": gate, "status": "completed",
            "verified_at": ts,
        })
        self.db.tables["adventure_journeys"][0]["updated_at"] = ts

    def depart(self, gate, days):
        # Simulate successful manual departure RPC.
        ts = self.at(days).isoformat()
        self.db.tables["adventure_travel_permissions"][0][
            "allowed_distance"
        ] = min(18, (gate + 1) * 3)

        self.db.tables["adventure_journeys"][0].update({
            "updated_at": ts,
            "travel_cursor_at": ts,
        })

    def test_stop_complete_resume_and_stop_again(self):
        self.assertEqual(self.distance(1), 1.0)
        self.assertEqual(self.distance(2), 2.0)
        self.assertEqual(self.distance(3), 3.0)
        self.assertEqual(self.distance(5), 3.0)

        self.complete_gate(1, 5)
        self.assertEqual(self.distance(5), 3.0)
        self.assertEqual(self.distance(8), 3.0)

        self.depart(1, 8)
        self.assertEqual(self.distance(8), 3.0)
        self.assertEqual(self.distance(9), 4.0)
        self.assertEqual(self.distance(10), 5.0)
        self.assertEqual(self.distance(11), 6.0)
        self.assertEqual(self.distance(15), 6.0)

    def test_no_retroactive_travel_after_puzzle_completion(self):
        self.assertEqual(self.distance(3), 3.0)
        self.assertEqual(self.distance(9), 3.0)

        self.complete_gate(1, 9)
        self.assertEqual(self.distance(12), 3.0)

        self.depart(1, 12)
        self.assertEqual(self.distance(12, 1), 3.0)
        self.assertEqual(self.distance(12, 23), 3.0)
        self.assertEqual(self.distance(13), 4.0)
        self.assertEqual(self.distance(15), 6.0)

    def test_polling_preserves_daily_clock(self):
        for hour in range(1, 24):
            self.assertEqual(self.distance(hours=hour), 0.0)

        self.assertEqual(self.distance(1), 1.0)
        self.assertEqual(self.distance(1, 12), 1.0)
        self.assertEqual(self.distance(2), 2.0)

    def test_energy_changes_at_daily_boundary(self):
        self.db.tables["moods"].append({
            "id": 11, "user_id": 1,
            "energy": 1,
            "recorded_at": self.at(hours=12).isoformat(),
        })

        self.assertAlmostEqual(self.distance(1), 1/3)

        self.db.tables["moods"].append({
            "id": 12, "user_id": 1,
            "energy": 5,
            "recorded_at": self.at(1, 12).isoformat(),
        })

        self.assertAlmostEqual(self.distance(2), 2.0)
        self.assertEqual(self.distance(3), 3.0)

    def test_final_segment_requires_manual_departure(self):
        for gate in range(1, 6):
            day = gate * 3
            self.assertEqual(self.distance(day), gate * 3)
            self.complete_gate(gate, day)

            if gate < 5:
                self.depart(gate, day)

        self.assertEqual(self.distance(20), 15.0)
        self.depart(5, 20)
        self.assertEqual(self.distance(21), 16.0)
        self.assertEqual(self.distance(22), 17.0)
        self.assertEqual(self.distance(23), 18.0)
        self.assertEqual(self.distance(30), 18.0)


if __name__ == "__main__":
    unittest.main()
