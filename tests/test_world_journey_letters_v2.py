from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from routers.notifications import sync_adventure_letters


def make_db(result):
    db = Mock()
    db.rpc.return_value.execute.return_value = SimpleNamespace(
        data=result
    )
    return db


@pytest.mark.parametrize("result", [
    {"ok": True, "handled": True, "created": True},
    {"ok": True, "handled": True, "created": False},
    {
        "ok": True, "handled": True, "created": False,
        "reason": "disabled",
    },
    {
        "ok": True, "handled": True, "created": False,
        "reason": "no_active_journey",
    },
    {
        "ok": True, "handled": True, "created": False,
        "reason": "no_pending_letter",
    },
])
def test_v2_handled_never_calls_legacy(result):
    db = make_db(result)

    with patch("routers.adventure.settle_journey") as legacy:
        sync_adventure_letters(db, 42)
        legacy.assert_not_called()

    db.rpc.assert_called_once_with(
        "sync_world_journey_letters_v2",
        {"p_user_id": 42},
    )
    db.table.assert_not_called()


def test_disabled_legacy_fallback():
    db = make_db({
        "ok": True,
        "handled": False,
        "created": False,
        "reason": "disabled",
    })

    with patch(
        "routers.adventure.settle_journey",
        return_value=None,
    ) as legacy:
        sync_adventure_letters(db, 42)
        legacy.assert_called_once_with(db, 42)


@pytest.mark.parametrize("result", [
    None,
    [],
    {},
    {"ok": False, "handled": True, "created": False},
    {"ok": True, "handled": "true", "created": False},
    {"ok": True, "handled": True},
    {"ok": True, "handled": False, "created": False},
    {
        "ok": True, "handled": False, "created": True,
        "reason": "disabled",
    },
])
def test_invalid_rpc_response_fails_closed(result):
    db = make_db(result)

    with patch("routers.adventure.settle_journey") as legacy:
        with pytest.raises(RuntimeError):
            sync_adventure_letters(db, 42)

        legacy.assert_not_called()

    db.table.assert_not_called()


def test_rpc_failure_never_falls_back():
    db = Mock()
    db.rpc.return_value.execute.side_effect = RuntimeError(
        "Database unavailable"
    )

    with patch("routers.adventure.settle_journey") as legacy:
        with pytest.raises(RuntimeError):
            sync_adventure_letters(db, 42)

        legacy.assert_not_called()

    db.table.assert_not_called()