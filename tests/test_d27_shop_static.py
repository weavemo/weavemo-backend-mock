# tests/test_d27_shop_static.py
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
SHOP = ROOT / "weavemo-frontend/src/components/world/CompanionShopPanel.tsx"
API = ROOT / "weavemo-frontend/src/api/unifiedShop.ts"


class D27ShopStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SHOP.read_text(encoding="utf-8")
        cls.api = API.read_text(encoding="utf-8")
        cls.buy = cls.source.split("async function buy(", 1)[1]
        cls.buy = cls.buy.split("\n  return (", 1)[0]

    def test_retry_is_scoped_to_quantity(self):
        self.assertIn(
            "const isRetry = previous?.quantity === quantity;",
            self.buy,
        )
        self.assertRegex(
            self.buy,
            r"const requestId = isRetry\s*\?\s*previous\.id\s*:\s*createUuid\(\)",
        )
        self.assertIn(
            "if (previous && previous.quantity !== quantity) return;",
            self.buy,
        )

    def test_changing_quantity_is_blocked_while_pending(self):
        self.assertIn(
            "if (requestIds.current.has(item.key)) return;",
            self.source,
        )
        self.assertIn(
            "const quantity = pending?.quantity ?? Math.min(",
            self.source,
        )
        self.assertIn(
            "limit === 0 || requestIds.current.has(item.key)",
            self.source,
        )

    def test_uncertain_network_error_preserves_id(self):
        catch = self.buy.split(
            "} catch (error) {", 1
        )[1].split("} finally {", 1)[0]

        self.assertIn(
            "uncertain: !definitive",
            catch,
        )
        self.assertRegex(
            catch,
            r"if \(definitive\)\s*\{\s*clearPurchaseIntent\(itemKey\);\s*\}",
        )
        self.assertEqual(
            catch.count("clearPurchaseIntent(itemKey)"),
            2,
        )
        self.assertNotIn("requestIds.current.delete(", catch)

    def test_definitive_rejections_clear_id(self):
        reasons = self.buy.split(
            "const definitive = [", 1
        )[1].split("].includes(detail?.reason)", 1)[0]

        for reason in (
            "request_conflict",
            "invalid_request",
            "quantity_limit",
            "item_not_found",
            "item_unavailable",
            "already_owned",
            "world_not_initialized",
            "user_not_found",
            "use_companion_purchase",
        ):
            self.assertIn(f'"{reason}"', reasons)

        self.assertRegex(
            self.buy,
            r'if \(detail\?\.reason === "insufficient_tokens"\)\s*\{\s*clearPurchaseIntent\(itemKey\);',
        )

    def test_intent_is_saved_before_purchase(self):
        self.assertLess(
            self.buy.index("savePurchaseIntent("),
            self.buy.index("await purchaseUnifiedItem("),
        )
        self.assertLess(
            self.buy.index("await purchaseUnifiedItem("),
            self.buy.index("clearPurchaseIntent(itemKey)"),
        )

        save = self.source.split(
            "function savePurchaseIntent(", 1
        )[1].split("function clearPurchaseIntent(", 1)[0]

        self.assertLess(
            save.index("sessionStorage.setItem("),
            save.index("requestIds.current = next"),
        )

    def test_purchase_intent_is_account_scoped(self):
        self.assertIn(
            "`weavemo:shop-purchases:${accountId}`",
            self.source,
        )
        self.assertIn(
            "<AccountShopPanel key={accountId} accountId={accountId} />",
            self.source,
        )
        self.assertIn(
            "currentShopAccount() !== accountId",
            self.buy,
        )
        self.assertIn(
            "readPurchaseIntents(storageKey)",
            self.source,
        )
        self.assertIn(
            "sessionStorage.getItem(key)",
            self.source,
        )

    def test_pending_retry_bypasses_ownership_limit(self):
        self.assertIn(
            "(!pending && limit === 0)",
            self.source,
        )
        self.assertRegex(
            self.buy,
            r"!isRetry\s*&&\s*\(quantity < 1 \|\| quantity > purchaseLimit\(item\)\)",
        )

        dialog = self.source.split(
            "function openPurchaseDialog(", 1
        )[1].split("async function buy(", 1)[0]

        self.assertLess(
            dialog.index("if (pending)"),
            dialog.index("quantity > purchaseLimit(item)"),
        )

    def test_storage_failure_blocks_purchase(self):
        self.assertIn("storageFailed ||", self.buy)
        self.assertIn("setStorageFailed(true)", self.buy)

        before_api = self.buy.split(
            "await purchaseUnifiedItem(", 1
        )[0]

        self.assertRegex(
            before_api,
            r"No purchase was submitted\.[\s\S]*?return;",
        )

    def test_api_preserves_request_identity(self):
        self.assertRegex(
            self.api,
            r"return purchaseCompanionItem\(\s*item\.care_item_key,\s*requestId,\s*quantity\s*\)",
        )
        self.assertIn("product_key: item.key", self.api)
        self.assertIn("request_id: requestId", self.api)
        self.assertIn("data.quantity !== quantity", self.api)


if __name__ == "__main__":
    unittest.main()
