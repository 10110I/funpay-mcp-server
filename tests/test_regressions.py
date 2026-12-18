"""Behavioral regressions from the original audit, without a real account."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from funpay_mcp import parsers
from funpay_mcp.account import FunPayAccount
from funpay_mcp.client import FunPayClient, FunPayError
from funpay_mcp.models import Balance


def fixture_client():
    client = FunPayClient("OFFLINE_FIXTURE_NOT_A_REAL_KEY")
    client.id, client.username, client.csrf_token = 123, "FIXTURE_SELLER", "FIXTURE_CSRF"
    client._min_interval = 0
    client.runner = Mock(return_value=[])
    return client


def test_mcp_balance_wrapper_matches_backend(monkeypatch):
    from funpay_mcp import server

    expected = Balance(
        total_rub=1, available_rub=1, total_usd=0, available_usd=0, total_eur=0, available_eur=0
    )

    class Backend:
        def get_balance(self):
            return expected

    monkeypatch.setattr(server, "_build_account", lambda: Backend())
    result = asyncio.run(server.mcp._tool_manager.call_tool("get_balance", {}))
    assert result == expected


def test_mcp_sales_wrapper_matches_backend(monkeypatch):
    from funpay_mcp import server

    class Backend:
        def get_sales(
            self, include_paid=True, include_closed=True, include_refunded=True, limit=100
        ):
            assert include_paid is False and limit == 3
            return []

    monkeypatch.setattr(server, "_build_account", lambda: Backend())
    assert (
        asyncio.run(
            server.mcp._tool_manager.call_tool("get_sales", {"include_paid": False, "limit": 3})
        )
        == []
    )


def test_default_mcp_surface_excludes_writes_and_includes_batch_reads():
    from funpay_mcp import server

    names = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert not names & {"refund", "save_lot", "delete_lot", "send_message", "raise_lots"}
    assert {"get_chats_histories", "get_orders_counters"} <= names


def test_get_query_does_not_nest_params(monkeypatch):
    client = fixture_client()
    capture = {}

    def get(url, **kwargs):
        capture.update(kwargs)
        return SimpleNamespace(status_code=200, text="", headers={})

    monkeypatch.setattr(client.session, "get", get)
    client.get("orders/trade", params={"exclude_paid": 1}, raise_not_200=True)
    assert capture["params"] == {"exclude_paid": 1}
    assert capture["allow_redirects"] is False


@pytest.mark.parametrize(
    "method,args",
    [
        ("refund", ("FIXTURE1",)),
        ("save_lot", (12, {"price": "10"})),
        ("delete_lot", (12,)),
        ("send_message", (12, "OFFLINE FIXTURE")),
        ("raise_lots", ([12],)),
    ],
)
def test_account_denies_mutations_without_policy(method, args):
    client = fixture_client()
    with pytest.raises(FunPayError):
        getattr(FunPayAccount(client), method)(*args)
    client.runner.assert_not_called()


@pytest.mark.parametrize(
    "html",
    ["", "<form action='/account/login'>Login</form>", "<div class='order-status'>Оплачен</div>"],
)
def test_order_parser_rejects_non_order_page(html):
    with pytest.raises(ValueError):
        parsers.parse_order_html(html, "FIXTURE1")


def test_unknown_trade_status_is_never_closed():
    html = '<a class="tc-item tc-status-new-state" href="/orders/FIXTURE1/">fixture</a>'
    status = parsers.parse_trade_page(html)[1][0]["status"]
    assert status == "unknown"


def test_public_catalog_real_structure_is_bounded_per_game():
    html = (Path(__file__).parent / "fixtures/public_catalog.html").read_text()
    rows = parsers.parse_categories(html)
    assert [row["id"] for row in rows] == [754, 655]
    assert [[sub["id"] for sub in row["subcategories"]] for row in rows] == [
        [3486, 3487, 3490],
        [3037, 3038, 3039, 3040, 3041],
    ]
    assert all(sub["category_id"] == row["id"] for row in rows for sub in row["subcategories"])
    assert parsers.parse_subcategories(html, 754) == rows[0]["subcategories"]
    assert len(parsers.parse_categories(html + html)) == 2


def test_shared_account_is_reused_and_closed(monkeypatch):
    from funpay_mcp import server

    monkeypatch.setenv("FUNPAY_GOLDEN_KEY", "OFFLINE_FIXTURE_NOT_A_REAL_KEY")
    one, two = server._build_account(), server._build_account()
    assert one is two and one.client.session is two.client.session
    close = Mock()
    monkeypatch.setattr(one.client.session, "close", close)
    server.close_account()
    close.assert_called_once()


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid/leak",
        "http://funpay.com/",
        "//example.invalid/leak",
        "https://funpay.com.evil.invalid/",
    ],
)
def test_credentials_never_sent_to_other_origins(url):
    client = fixture_client()
    with pytest.raises((ValueError, FunPayError)):
        client.get(url)


def test_lot_fields_exclude_csrf_and_unrelated_forms():
    html = '<form action="/account/login"><input name="password" value="FIXTURE"></form>'
    with pytest.raises(ValueError):
        parsers.parse_lot_fields(html)
