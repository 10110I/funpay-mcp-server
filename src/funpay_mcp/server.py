"""FastMCP server exposing FunPay operations as MCP tools.

Run with: python -m funpay_mcp
"""
from __future__ import annotations

import os
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

from . import __version__
from .account import FunPayAccount
from .client import FunPayClient
from .models import (
    Balance,
    Category,
    ChatShortcut,
    LotFields,
    LotShortcut,
    Message,
    Order,
    OrderShortcut,
    Profile,
    RefundResult,
    SaveLotResult,
    SendMessageResult,
    SubCategory,
    UserProfile,
)


def _build_account() -> FunPayAccount:
    golden_key = os.environ.get("FUNPAY_GOLDEN_KEY")
    if not golden_key:
        raise RuntimeError("FUNPAY_GOLDEN_KEY environment variable is not set")
    user_agent = os.environ.get("FUNPAY_USER_AGENT")
    timeout = float(os.environ.get("FUNPAY_TIMEOUT", "15"))
    proxy: Optional[dict[str, str]] = None
    proxy_url = os.environ.get("FUNPAY_PROXY")
    if proxy_url:
        proxy = {"http": proxy_url, "https": proxy_url}
    locale = os.environ.get("FUNPAY_LOCALE", "ru")
    client = FunPayClient(
        golden_key=golden_key,
        user_agent=user_agent,
        timeout=timeout,
        proxy=proxy,
        locale=locale,
    )
    return FunPayAccount(client)


mcp = FastMCP(
    name="funpay",
    instructions=(
        "FunPay MCP server. Tools read and mutate a single FunPay account; "
        "the golden_key is read from FUNPAY_GOLDEN_KEY env var. Mutating tools "
        "(send_message, save_lot, delete_lot, refund) require the AI to be "
        "explicitly authorized by the user before calling them."
    ),
)


@mcp.tool()
def get_me() -> Profile:
    return _build_account().get_me()


@mcp.tool()
def get_user(user_id: int) -> UserProfile:
    return _build_account().get_user(user_id)


@mcp.tool()
def get_balance(lot_id: int = 0) -> Balance:
    return _build_account().get_balance(lot_id)


@mcp.tool()
def get_chats() -> list[ChatShortcut]:
    return _build_account().get_chats()


@mcp.tool()
def get_chat_history(chat_id: int | str, last_message_id: int | None = None) -> list[Message]:
    return _build_account().get_chat_history(chat_id, last_message_id)


@mcp.tool()
def send_message(chat_id: int | str, text: str, interlocutor_id: int | None = None) -> SendMessageResult:
    return _build_account().send_message(chat_id, text, interlocutor_id)


@mcp.tool()
def get_sales(
    include_paid: bool = True,
    include_closed: bool = True,
    include_refunded: bool = True,
    start_from: str | None = None,
    limit: int = 100,
) -> list[OrderShortcut]:
    return _build_account().get_sales(include_paid, include_closed, include_refunded, start_from, limit)


@mcp.tool()
def get_order(order_id: str) -> Order:
    return _build_account().get_order(order_id)


@mcp.tool()
def refund(order_id: str) -> RefundResult:
    return _build_account().refund(order_id)


@mcp.tool()
def get_my_lots(subcategory_id: int) -> list[LotShortcut]:
    return _build_account().get_my_lots(subcategory_id)


@mcp.tool()
def get_lot_fields(lot_id: int) -> LotFields:
    return _build_account().get_lot_fields(lot_id)


@mcp.tool()
def save_lot(lot_id: int, fields: dict[str, Any]) -> SaveLotResult:
    return _build_account().save_lot(lot_id, fields)


@mcp.tool()
def delete_lot(lot_id: int) -> SaveLotResult:
    return _build_account().delete_lot(lot_id)


@mcp.tool()
def get_categories() -> list[Category]:
    return _build_account().get_categories()


@mcp.tool()
def get_subcategories(category_id: int) -> list[SubCategory]:
    return _build_account().get_subcategories(category_id)


@mcp.tool()
def raise_lots(lot_ids: list[int]) -> dict:
    return _build_account().raise_lots(lot_ids)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
