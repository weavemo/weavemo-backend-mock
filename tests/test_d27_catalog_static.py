# tests/test_d27_catalog_static.py
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent / "weavemo-frontend" / "src"


def test_shop_reward_catalog_navigation():
    shop = (ROOT / "pages/CompanionShopPage.tsx").read_text(encoding="utf-8")
    rewards = (ROOT / "pages/RewardsPage.tsx").read_text(encoding="utf-8")
    assert 'to="/rewards?tab=customize"' in shop
    assert 'to="/world/shop"' in rewards
    assert "CompanionShopPanel" in shop
    assert "SkinTabs" in rewards and "SkinCatalog" in rewards


def test_reward_ownership_remains_separate():
    shop = (ROOT / "components/world/CompanionShopPanel.tsx").read_text(encoding="utf-8")
    api = (ROOT / "api/unifiedShop.ts").read_text(encoding="utf-8")
    reward = (ROOT / "components/reward/SkinCatalog.tsx").read_text(encoding="utf-8")
    ownership = (BACKEND / "services/reward_ownership.py").read_text(encoding="utf-8")

    assert "await purchaseUnifiedItem(" in shop
    assert 'if (item.category === "care")' in api
    assert "return purchaseCompanionItem(" in api
    assert '"/world/shop/orders"' in api
    assert api.index("return purchaseCompanionItem(") < api.index('"/world/shop/orders"')
    assert "owned.has(skin.key)" in reward
    assert 'table("user_reward_inventory")' in ownership
    assert '.eq("user_id", auth_uid)' in ownership
