"""Live smoke test against real FunPay. Requires FUNPAY_GOLDEN_KEY and
FUNPAY_USER_AGENT in the environment.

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
    from funpay_mcp.models import Profile, Balance, ChatShortcut, Message, OrderShortcut

    key = os.environ.get("FUNPAY_GOLDEN_KEY")
    ua = os.environ.get("FUNPAY_USER_AGENT")
    if not key or not ua:
        print("SKIP: set FUNPAY_GOLDEN_KEY and FUNPAY_USER_AGENT to run this test")
        return 0

    client = FunPayClient(golden_key=key, user_agent=ua, timeout=30)
    account = FunPayAccount(client)

    print("--- get_me ---")
    me: Profile = account.get_me()
    print(f"id={me.id} username={me.username}")

    print("\n--- get_balance ---")
    bal: Balance = account.get_balance()
    print(f"RUB: {bal.available_rub} / total {bal.total_rub}")
    print(f"USD: {bal.available_usd} / total {bal.total_usd}")
    print(f"EUR: {bal.available_eur} / total {bal.total_eur}")

    print("\n--- get_chats (via runner) ---")
    chats: list[ChatShortcut] = account.get_chats()
    print(f"total chats: {len(chats)}")
    for c in chats[:5]:
        print(f"  - {c.id} | {c.name} | unread={c.unread_count} | last='{c.last_message_text}'")

    if chats:
        chat_id = chats[0].id
        print(f"\n--- get_chat_history(chat_id={chat_id}) ---")
        msgs: list[Message] = account.get_chat_history(chat_id)
        print(f"messages: {len(msgs)}")
        for m in msgs[:5]:
            text = (m.text or "")[:120]
            incoming = "<-" if m.is_incoming else "->"
            author = m.author or f"id={m.author_id}"
            print(f"  {incoming} [{m.id}] {author}: {text}")

    print("\n--- get_chats_histories (batch, first 3) ---")
    if chats:
        hist = account.get_chats_histories([c.id for c in chats[:3]])
        for cid, msgs in hist.items():
            print(f"  chat {cid}: {len(msgs)} messages")

    print("\n--- get_orders_counters ---")
    counters = account.get_orders_counters()
    print(f"  buyer: {counters.get('buyer')}, seller: {counters.get('seller')}")

    print("\n--- get_sales (first 5) ---")
    sales: list[OrderShortcut] = account.get_sales(limit=5)
    for s in sales:
        print(f"  #{s.id} | {s.description[:60]} | {s.price} {s.currency} | {s.status} | buyer={s.buyer_username}")

    print("\nALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
