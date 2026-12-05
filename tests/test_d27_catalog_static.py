# tests/test_d27_catalog_static.py
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "weavemo-frontend" / "src"

def test_shop_reward_catalog_navigation():
    shop = (ROOT / "pages/CompanionShopPage.tsx").read_text(encoding="utf-8")
    rewards = (ROOT / "pages/RewardsPage.tsx").read_text(encoding="utf-8")
    assert 'to="/rewards?tab=customize"' in shop
    assert 'to="/world/shop"' in rewards
    assert 'CompanionShopPanel' in shop
    assert 'SkinTabs' in rewards and 'SkinCatalog' in rewards

def test_reward_ownership_remains_separate():
    shop = (ROOT / "components/world/CompanionShopPanel.tsx").read_text(encoding="utf-8")
    reward = (ROOT / "components/reward/SkinCatalog.tsx").read_text(encoding="utf-8")
    assert 'purchaseCompanionItem(' in shop
    assert 'owned.has(skin.key)' in reward
