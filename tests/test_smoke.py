"""Smoke test: import the package and verify wiring without touching FunPay.

Run: python -m pytest tests/test_smoke.py -v
or:  python tests/test_smoke.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def test_imports() -> None:
    from funpay_mcp import __version__
    from funpay_mcp.client import FunPayClient
    from funpay_mcp.account import FunPayAccount
    from funpay_mcp.models import (
        Balance, ChatShortcut, Message, Order, OrderShortcut, Profile, RefundResult,
        SaveLotResult, SendMessageResult, SubCategory, UserProfile,
    )
    from funpay_mcp.parsers import (
        parse_profile, parse_balance, parse_chats, parse_chat_history,
        parse_orders, parse_order, parse_my_lots, parse_lot_fields,
        parse_categories, parse_subcategories, parse_user_profile,
    )
    from funpay_mcp.server import mcp, _build_account
    assert __version__
    assert FunPayClient
    assert FunPayAccount


def test_client_rejects_empty_key() -> None:
    from funpay_mcp.client import FunPayClient
    import pytest
    with pytest.raises(ValueError):
        FunPayClient(golden_key="")


def test_server_requires_env() -> None:
    from funpay_mcp.server import _build_account
    import pytest
    old = os.environ.pop("FUNPAY_GOLDEN_KEY", None)
    try:
        with pytest.raises(RuntimeError):
            _build_account()
    finally:
        if old is not None:
            os.environ["FUNPAY_GOLDEN_KEY"] = old


def test_parsers_handle_empty_html() -> None:
    from funpay_mcp.parsers import (
        parse_chat_history, parse_chats, parse_orders, parse_my_lots,
        parse_categories, parse_subcategories, parse_lot_fields, parse_user_profile,
    )
    assert parse_chat_history("") == []
    assert parse_chats("") == []
    assert parse_orders("")[1] == []
    assert parse_my_lots("") == []
    assert parse_categories("") == []
    assert parse_subcategories("", 1) == []
    assert parse_lot_fields("") == {}
    assert parse_user_profile("", 0)["id"] == 0


def test_balance_parser_missing_widget() -> None:
    from funpay_mcp.parsers import parse_balance
    import pytest
    with pytest.raises(ValueError):
        parse_balance("<html></html>")


def test_models_serialize() -> None:
    from funpay_mcp.models import Profile, Balance, Message
    p = Profile(id=1, username="alice")
    assert p.model_dump_json()
    b = Balance(total_rub=10.0, available_rub=5.0, total_usd=0.0, available_usd=0.0,
                total_eur=0.0, available_eur=0.0)
    assert b.available_rub == 5.0
    m = Message(id=1, chat_id=42, text="hi")
    assert m.is_incoming is False
