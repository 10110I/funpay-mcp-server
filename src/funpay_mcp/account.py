"""High-level FunPay operations. Each public method returns a Pydantic model
defined in models.py. The request flow is reproduced from observed FunPay web
traffic and mirrors what FunPayCardinal's Account class does; this file does
NOT import FunPayCardinal.
"""
from __future__ import annotations

from typing import Any, Optional

from . import parsers
from .client import (
    FunPayClient,
    FunPayError,
    RefundError,
    RequestFailedError,
    UnauthorizedError,
)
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


class FunPayAccount:
    def __init__(self, client: FunPayClient) -> None:
        self.client = client

    def initialize(self) -> Profile:
        user_id, username, _ = self.client.initialize()
        return Profile(id=user_id, username=username)

    def get_me(self) -> Profile:
        return self.initialize()

    def get_user(self, user_id: int) -> UserProfile:
        response = self.client.get(f"users/{user_id}/", raise_not_200=True)
        soup_data = parsers.parse_profile(response.text)
        username = soup_data.get("username") or ""
        return UserProfile(
            id=user_id,
            username=username,
            avatar=None,
            banned=False,
            registration_date=None,
        )

    def get_balance(self) -> Balance:
        self.client.ensure_initialized()
        response = self.client.get("account/balance", raise_not_200=True)
        data = parsers.parse_balance(response.text)
        return Balance(**data)

    def get_chats(self) -> list[ChatShortcut]:
        self.client.ensure_initialized()
        if self.client.id is None:
            self.initialize()
        objects = self.client.runner([
            {"type": "chat_bookmarks", "id": self.client.id, "tag": "00000000", "data": False},
        ])
        raw = parsers.parse_chat_bookmarks(objects)
        return [ChatShortcut(**{k: v for k, v in c.items() if k in ChatShortcut.model_fields}) for c in raw]

    def get_chat_history(self, chat_id: int | str, last_message_id: int | None = None) -> list[Message]:
        self.client.ensure_initialized()
        if self.client.id is None:
            self.initialize()
        last_msg = -1 if last_message_id is None else int(last_message_id)
        objects = self.client.runner([
            {
                "type": "chat_node",
                "id": int(chat_id) if str(chat_id).isdigit() else chat_id,
                "tag": "00000000",
                "data": {"node": int(chat_id) if str(chat_id).isdigit() else chat_id,
                         "last_message": last_msg, "content": ""},
            },
        ])
        history = parsers.parse_chat_history(objects, self_id=self.client.id)
        messages = history.get(int(chat_id) if str(chat_id).isdigit() else chat_id, [])
        result = []
        for m in messages:
            allowed = {k: v for k, v in m.items() if k in Message.model_fields}
            result.append(Message(**allowed))
        return result

    def get_chats_histories(self, chat_ids: list[int]) -> dict[int, list[Message]]:
        """Batch fetch histories for multiple chats in one runner/ request."""
        self.client.ensure_initialized()
        if self.client.id is None:
            self.initialize()
        objects = [
            {
                "type": "chat_node",
                "id": cid,
                "tag": "00000000",
                "data": {"node": cid, "last_message": -1, "content": ""},
            }
            for cid in chat_ids
        ]
        runner_objs = self.client.runner(objects)
        history = parsers.parse_chat_history(runner_objs, self_id=self.client.id)
        return {
            cid: [Message(**{k: v for k, v in m.items() if k in Message.model_fields})
                  for m in history.get(cid, [])]
            for cid in chat_ids
        }

    def get_orders_counters(self) -> dict:
        self.client.ensure_initialized()
        if self.client.id is None:
            self.initialize()
        objects = self.client.runner([
            {"type": "orders_counters", "id": self.client.id, "tag": "00000000", "data": False},
        ])
        return parsers.parse_orders_counters(objects)

    def send_message(self, chat_id: int | str, text: str, interlocutor_id: int | None = None) -> SendMessageResult:
        self.client.ensure_initialized()
        if self.client.id is None:
            self.initialize()
        request_body = {
            "type": "chat_message",
            "node": int(chat_id) if str(chat_id).isdigit() else chat_id,
            "content": text,
            "csrf_token": self.client.csrf_token,
        }
        if interlocutor_id is not None:
            request_body[" interlocutor_id"] = interlocutor_id
        objects = self.client.runner([], request=request_body)
        msg_id = 0
        for obj in objects or []:
            if obj.get("type") == "chat_message" and isinstance(obj.get("data"), dict):
                msg_id = int(obj["data"].get("id") or 0)
        message = Message(
            id=msg_id,
            text=text,
            chat_id=chat_id,
            author=self.client.username,
            author_id=self.client.id,
            is_incoming=False,
        )
        return SendMessageResult(message=message, chat_id=chat_id)

    def get_sales(self, include_paid: bool = True, include_closed: bool = True, include_refunded: bool = True, limit: int = 100) -> list[OrderShortcut]:
        self.client.ensure_initialized()
        params: dict[str, Any] = {}
        if not include_paid:
            params["exclude_paid"] = 1
        if not include_closed:
            params["exclude_closed"] = 1
        if not include_refunded:
            params["exclude_refunded"] = 1
        response = self.client.get("orders/trade", params=params, raise_not_200=True)
        _, orders, _ = parsers.parse_trade_page(response.text)
        return [OrderShortcut(**o) for o in orders[:limit]]

    def get_order(self, order_id: str) -> Order:
        response = self.client.get(f"orders/{order_id}/", raise_not_200=True)
        data = parsers.parse_order_html(response.text, order_id)
        return Order(**data)

    def refund(self, order_id: str) -> RefundResult:
        self.client.ensure_initialized()
        request_body = {
            "type": "order_refund",
            "id": order_id,
            "csrf_token": self.client.csrf_token,
        }
        objects = self.client.runner([], request=request_body)
        success = True
        msg = None
        for obj in objects or []:
            if obj.get("type") == "order_refund" and isinstance(obj.get("data"), dict):
                if obj["data"].get("error"):
                    raise RefundError(obj["data"].get("msg") or "refund failed")
                msg = obj["data"].get("msg")
        return RefundResult(order_id=order_id, success=success, message=msg)

    def get_my_lots(self, subcategory_id: int) -> list[LotShortcut]:
        response = self.client.get("lots/my", params={"subcategory": subcategory_id}, raise_not_200=True)
        return [LotShortcut(**l) for l in parsers.parse_my_lots(response.text)]

    def get_lot_fields(self, lot_id: int) -> LotFields:
        response = self.client.get(f"lots/offer/edit/{lot_id}", raise_not_200=True)
        return LotFields(lot_id=lot_id, fields=parsers.parse_lot_fields(response.text))

    def save_lot(self, lot_id: int, fields: dict[str, Any]) -> SaveLotResult:
        self.client.ensure_initialized()
        request_body = {
            "type": "lot_save",
            "offer_id": lot_id,
            "fields": fields,
            "csrf_token": self.client.csrf_token,
        }
        objects = self.client.runner([], request=request_body)
        success = True
        msg = None
        for obj in objects or []:
            if obj.get("type") == "lot_save" and isinstance(obj.get("data"), dict):
                if obj["data"].get("error"):
                    raise FunPayError(obj["data"].get("msg") or "save_lot failed")
                msg = obj["data"].get("msg")
        return SaveLotResult(lot_id=lot_id, success=success, message=msg)

    def delete_lot(self, lot_id: int) -> SaveLotResult:
        return self.save_lot(lot_id, {"deleted": "1"})

    def get_categories(self) -> list[Category]:
        response = self.client.get("", raise_not_200=True)
        return [Category(**c) for c in parsers.parse_categories(response.text)]

    def get_subcategories(self, category_id: int) -> list[SubCategory]:
        response = self.client.get(f"catalog/{category_id}/", raise_not_200=True)
        return [SubCategory(**s) for s in parsers.parse_subcategories(response.text, category_id)]

    def raise_lots(self, lot_ids: list[int]) -> dict:
        self.client.ensure_initialized()
        request_body = {
            "type": "lots_raise",
            "ids": lot_ids,
            "csrf_token": self.client.csrf_token,
        }
        objects = self.client.runner([], request=request_body)
        for obj in objects or []:
            if obj.get("type") == "lots_raise" and isinstance(obj.get("data"), dict):
                return obj["data"]
        return {}
