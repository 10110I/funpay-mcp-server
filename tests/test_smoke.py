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
        parse_chat_bookmarks, parse_chat_history, parse_orders_counters,
        parse_runner_objects, parse_profile, parse_balance, parse_trade_page,
        parse_order_html, parse_my_lots, parse_categories, parse_subcategories,
        parse_lot_fields,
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


def test_parsers_handle_empty_inputs() -> None:
    from funpay_mcp.parsers import (
        parse_chat_bookmarks, parse_chat_history, parse_orders_counters,
        parse_runner_objects, parse_trade_page, parse_my_lots,
        parse_categories, parse_subcategories, parse_lot_fields,
    )
    assert parse_chat_bookmarks([]) == []
    assert parse_chat_history([]) == {}
    assert parse_orders_counters([]) == {"buyer": None, "seller": None}
    assert parse_runner_objects([]) == {}
    assert parse_trade_page("")[1] == []
    assert parse_my_lots("") == []
    assert parse_categories("") == []
    assert parse_subcategories("", 1) == []
    assert parse_lot_fields("") == {}


def test_balance_parser_missing_widget() -> None:
    from funpay_mcp.parsers import parse_balance
    import pytest
    with pytest.raises(ValueError):
        parse_balance("<html></html>")


def test_balance_parser_new_widget() -> None:
    from funpay_mcp.parsers import parse_balance
    html = (
        '<html><body>'
        '<h1 class="page-header balances-header">'
        'Финансы'
        '<span class="balances-list">'
        '<span class="balances-delimiter">·</span>'
        '<span class="balances-value">0.54 ₽</span>'
        '<span class="balances-delimiter">·</span>'
        '<span class="balances-value">0 $</span>'
        '<span class="balances-delimiter">·</span>'
        '<span class="balances-value">0 €</span>'
        '</span>'
        '</h1>'
        '</body></html>'
    )
    data = parse_balance(html)
    assert data == {
        "total_rub": 0.54, "available_rub": 0.54,
        "total_usd": 0.0, "available_usd": 0.0,
        "total_eur": 0.0, "available_eur": 0.0,
    }


def test_balance_parser_handles_missing_currency() -> None:
    """A balances-list missing one of the currencies must default to 0, not raise."""
    from funpay_mcp.parsers import parse_balance
    html = (
        '<html><body>'
        '<span class="balances-list">'
        '<span class="balances-value">1234.50 ₽</span>'
        '</span>'
        '</body></html>'
    )
    data = parse_balance(html)
    assert data["total_rub"] == 1234.5
    assert data["available_rub"] == 1234.5
    assert data["total_usd"] == 0.0
    assert data["total_eur"] == 0.0


def test_models_serialize() -> None:
    from funpay_mcp.models import Profile, Balance, Message
    p = Profile(id=1, username="alice")
    assert p.model_dump_json()
    b = Balance(total_rub=10.0, available_rub=5.0, total_usd=0.0, available_usd=0.0,
                total_eur=0.0, available_eur=0.0)
    assert b.available_rub == 5.0
    m = Message(id=1, chat_id=42, text="hi")
    assert m.is_incoming is False


def test_chat_history_runner_payload() -> None:
    from funpay_mcp.parsers import parse_chat_history
    payload = [
        {
            "type": "chat_node",
            "id": 123,
            "tag": "abc",
            "data": {
                "node": {"id": 123, "name": "users-1-2", "silent": False},
                "messages": [
                    {"id": 1, "author": 0, "html": "<div class=\"chat-msg\"><div class=\"chat-msg-text\">hi</div></div>"},
                    {"id": 2, "author": 1, "html": "<div class=\"chat-msg\"><div class=\"chat-msg-text\">hello</div></div>"},
                ],
            },
        }
    ]
    history = parse_chat_history(payload, self_id=1)
    assert 123 in history
    assert len(history[123]) == 2
    assert history[123][0]["text"] == "hi"
    assert history[123][1]["is_incoming"] is False
    assert history[123][0]["is_incoming"] is True
