# tests/test_d26_album_static.py
"""Dependency-free regression checks; does not connect to Supabase."""
import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
ROUTER = ROOT / 'routers' / 'daily_mystery.py'
SQL = ROOT / 'sql' / '20261124_daily_mystery_d26.sql'
GROWTH_SQL = ROOT / 'sql' / '20261124_d26_memory_growth.sql'


class D26StaticChecks(unittest.TestCase):
    def test_router_parses(self):
        ast.parse(ROUTER.read_text(encoding='utf-8'))

    def test_album_paginates_without_100_photo_cap(self):
        source = ROUTER.read_text(encoding='utf-8')
        album = source.split('def album(', 1)[1].split('@router.get(', 1)[0]
        self.assertIn('.range(len(rows), len(rows) + batch_size - 1)', album)
        self.assertIn('if len(batch) < batch_size:', album)
        self.assertNotIn('.limit(100)', album)
        self.assertIn('.eq("user_id", _uid(user))', album)

    def test_photo_requires_owner(self):
        source = ROUTER.read_text(encoding='utf-8')
        entry = source.split('def _entry(', 1)[1].split('@router.post(', 1)[0]
        self.assertIn('.eq("user_id", uid)', entry)

    def test_reward_rpc_has_row_lock(self):
        sql = SQL.read_text(encoding='utf-8').lower()
        self.assertIn('d26_complete_photo', sql)
        self.assertIn('for update', sql)

    def test_growth_awards_have_conflict_protection(self):
        sql = GROWTH_SQL.read_text(encoding='utf-8').lower()
        self.assertIn('on conflict', sql)


if __name__ == '__main__':
    unittest.main()
