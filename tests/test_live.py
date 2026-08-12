"""Live smoke test against real FunPay. Requires FUNPAY_GOLDEN_KEY and
FUNPAY_USER_AGENT in the environment. Only performs read-only operations:
get_me, get_balance, get_chats.

Run: FUNPAY_GOLDEN_KEY=... FUNPAY_USER_AGENT=... python tests/test_live.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def main() -> int:
    from funpay_mcp.client import FunPayClient
    from funpay_mcp.account import FunPayAccount
    from funpay_mcp.models import Profile, Balance, ChatShortcut

    key = os.environ.get("FUNPAY_GOLDEN_KEY")
    ua = os.environ.get("FUNPAY_USER_AGENT")
    if not key or not ua:
        print("SKIP: set FUNPAY_GOLDEN_KEY and FUNPAY_USER_AGENT to run this test")
        return 0

    client = FunPayClient(golden_key=key, user_agent=ua, timeout=20)
    account = FunPayAccount(client)

    print("--- get_me ---")
    me: Profile = account.get_me()
    print(f"id={me.id} username={me.username} active_sales={me.active_sales} active_purchases={me.active_purchases}")
    assert me.id is not None and me.id > 0

    print("\n--- get_balance ---")
    bal: Balance = account.get_balance(me.id)
    print(f"RUB: {bal.available_rub} / total {bal.total_rub}")
    print(f"USD: {bal.available_usd} / total {bal.total_usd}")
    print(f"EUR: {bal.available_eur} / total {bal.total_eur}")

    print("\n--- get_chats ---")
    chats: list[ChatShortcut] = account.get_chats()
    print(f"total chats: {len(chats)}")
    for c in chats[:5]:
        print(f"  - {c.id} | {c.name} | unread={c.unread_count} | last='{c.last_message_text}'")

    print("\nALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
