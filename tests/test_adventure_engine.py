# tests/test_adventure_engine.py
import unittest
from datetime import datetime, timedelta, timezone

from services.adventure_engine import advance, parse_time, REGION_DISTANCE


class AdventureEngineTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 11, 23, tzinfo=timezone.utc)

    def test_energy_controls_daily_distance(self):
        for energy, expected in [(1, 1/3), (2, 2/3), (3, 1), (4, 4/3), (5, 5/3)]:
            with self.subTest(energy=energy):
                result = advance(0, energy, self.start, self.start + timedelta(days=1))
                self.assertAlmostEqual(result, expected)

    def test_no_movement_before_24_hours(self):
        result = advance(3, 3, self.start, self.start + timedelta(hours=12))
        self.assertEqual(result, 3.0)

    def test_segment_arrival_days(self):
        for energy, days in [(1,9),(2,5),(3,3),(4,3),(5,2)]:
            with self.subTest(energy=energy):
                before = advance(
                    0, energy, self.start,
                    self.start + timedelta(days=days-1)
                )
                arrival = advance(
                    0, energy, self.start,
                    self.start + timedelta(days=days)
                )
                self.assertLess(before, 3)
                self.assertGreaterEqual(arrival, 3)

    def test_distance_never_exceeds_region_limit(self):
        result = advance(17, 3, self.start, self.start + timedelta(days=2))
        self.assertEqual(result, REGION_DISTANCE)

    def test_time_cannot_move_backwards(self):
        result = advance(6, 3, self.start, self.start - timedelta(hours=1))
        self.assertEqual(result, 6)

    def test_timezone_is_required(self):
        with self.assertRaises(ValueError):
            parse_time(datetime(2026, 11, 23))


if __name__ == "__main__":
    unittest.main()
