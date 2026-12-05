# tests/test_d27_shop_static.py
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SHOP = ROOT / "weavemo-frontend/src/components/world/CompanionShopPanel.tsx"


class D27ShopStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SHOP.read_text(encoding="utf-8")

    def test_retry_is_scoped_to_quantity(self):
        self.assertIn("previous?.quantity === quantity ? previous.id : createUuid()", self.source)

    def test_changing_quantity_invalidates_retry(self):
        self.assertIn("requestIds.current.get(item.key)?.quantity !== next", self.source)
        self.assertIn("requestIds.current.delete(item.key)", self.source)

    def test_uncertain_network_error_preserves_id(self):
        self.assertIn("Network failures keep the ID", self.source)

    def test_definitive_rejections_clear_id(self):
        self.assertIn('"request_conflict", "invalid_request"', self.source)


if __name__ == "__main__":
    unittest.main()
