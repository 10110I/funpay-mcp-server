"""High-level FunPay operations. Each public method returns a Pydantic model
defined in models.py. The request flow is reproduced from observed FunPay web
traffic; this file does NOT import FunPayCardinal.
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
        response = self.client.get("/", raise_not_200=True)
        self.client.update_csrf_from_html(response.text)
        data = parsers.parse_profile(response.text)
        if data["id"] is None:
            raise UnauthorizedError("Profile not detected; check the golden_key")
        return Profile(**{k: v for k, v in data.items() if v is not None})

    def get_me(self) -> Profile:
        return self.initialize()

    def get_user(self, user_id: int) -> UserProfile:
        response = self.client.get(f"users/{user_id}/", raise_not_200=True)
        self.client.update_csrf_from_html(response.text)
        data = parsers.parse_user_profile(response.text, user_id)
        return UserProfile(**data)

    def get_balance(self, lot_id: int = 0) -> Balance:
        if self.client.csrf_token is None:
            self.initialize()
        response = self.client.get("/", raise_not_200=True)
        self.client.update_csrf_from_html(response.text)
        data = parsers.parse_balance(response.text)
        return Balance(**data)

    def get_chats(self) -> list[ChatShortcut]:
        response = self.client.get("chat/", raise_not_200=True)
        self.client.update_csrf_from_html(response.text)
        return [ChatShortcut(**c) for c in parsers.parse_chats(response.text)]

    def get_chat_history(self, chat_id: int | str, last_message_id: int | None = None) -> list[Message]:
        if self.client.csrf_token is None:
            self.initialize()
        params: dict[str, Any] = {"node": chat_id}
        if last_message_id is not None:
            params["last_message"] = last_message_id
        headers = {
            "accept": "*/*",
            "x-requested-with": "XMLHttpRequest",
        }
        try:
            response = self.client.get("chat/history", headers=headers, raise_not_200=True, **params)
        except Exception:
            return []
        raw_text = response.text
        self.client.update_csrf_from_html(raw_text)
        if raw_text.strip().startswith("{"):
            try:
                import json
                data = json.loads(raw_text)
            except ValueError:
                data = None
        else:
            data = None
        if data is not None:
            raw_messages = parsers.parse_chat_history(data)
        else:
            raw_messages = parsers.parse_chat_history(raw_text)
        messages = []
        for m in raw_messages:
            m["chat_id"] = m.get("chat_id") or chat_id
            if "is_incoming" not in m:
                m["is_incoming"] = bool(m.get("author_id") and m.get("author_id") != self.client.id)
            allowed = {k: v for k, v in m.items() if k in Message.model_fields}
            messages.append(Message(**allowed))
        return messages

    def send_message(
        self,
        chat_id: int | str,
        text: str | None = None,
        interlocutor_id: int | None = None,
    ) -> SendMessageResult:
        if self.client.csrf_token is None:
            self.initialize()
        headers = {
            "accept": "*/*",
            "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
            "x-requested-with": "XMLHttpRequest",
        }
        payload: dict[str, Any] = {
            "node": chat_id,
            "csrf_token": self.client.csrf_token,
        }
        if text is not None:
            payload["content"] = text
        if interlocutor_id is not None:
            payload[" interlocutor_id"] = interlocutor_id
        response = self.client.post("chat/send", payload, headers=headers)
        try:
            data = response.json()
        except ValueError as exc:
            raise RequestFailedError("FunPay did not return JSON for chat/send") from exc
        if data.get("error"):
            raise FunPayError(data.get("msg") or "send_message failed")
        msg_id = int(data.get("msgid") or data.get("id") or 0)
        message = Message(
            id=msg_id,
            text=text,
            chat_id=chat_id,
            author=self.client.username,
            author_id=self.client.id,
            is_incoming=False,
        )
        return SendMessageResult(message=message, chat_id=chat_id)

    def get_sales(
        self,
        include_paid: bool = True,
        include_closed: bool = True,
        include_refunded: bool = True,
        start_from: str | None = None,
        limit: int = 100,
    ) -> list[OrderShortcut]:
        params: dict[str, Any] = {}
        if not include_paid:
            params["exclude_paid"] = 1
        if not include_closed:
            params["exclude_closed"] = 1
        if not include_refunded:
            params["exclude_refunded"] = 1
        if start_from:
            params["start_from"] = start_from
        response = self.client.get("orders/trade", raise_not_200=True, **params)
        self.client.update_csrf_from_html(response.text)
        _, orders, _ = parsers.parse_orders(response.text)
        return [OrderShortcut(**o) for o in orders[:limit]]

    def get_order(self, order_id: str) -> Order:
        response = self.client.get(f"orders/{order_id}/", raise_not_200=True)
        self.client.update_csrf_from_html(response.text)
        data = parsers.parse_order(response.text, order_id)
        return Order(**data)

    def refund(self, order_id: str) -> RefundResult:
        if self.client.csrf_token is None:
            self.initialize()
        headers = {
            "accept": "*/*",
            "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
            "x-requested-with": "XMLHttpRequest",
        }
        payload = {
            "id": order_id,
            "csrf_token": self.client.csrf_token,
        }
        response = self.client.post("orders/refund", payload, headers=headers)
        try:
            data = response.json()
        except ValueError as exc:
            raise RequestFailedError("FunPay did not return JSON for orders/refund") from exc
        if data.get("error"):
            raise RefundError(
                f"Refund rejected: {data.get('msg')}",
            )
        return RefundResult(order_id=order_id, success=True, message=data.get("msg"))

    def get_my_lots(self, subcategory_id: int) -> list[LotShortcut]:
        response = self.client.get(
            "lots/my",
            raise_not_200=True,
            subcategory=subcategory_id,
        )
        self.client.update_csrf_from_html(response.text)
        return [LotShortcut(**l) for l in parsers.parse_my_lots(response.text)]

    def get_lot_fields(self, lot_id: int) -> LotFields:
        response = self.client.get(f"lots/offer/edit/{lot_id}", raise_not_200=True)
        self.client.update_csrf_from_html(response.text)
        return LotFields(lot_id=lot_id, fields=parsers.parse_lot_fields(response.text))

    def save_lot(self, lot_id: int, fields: dict[str, Any]) -> SaveLotResult:
        if self.client.csrf_token is None:
            self.initialize()
        payload = dict(fields)
        payload["offer_id"] = lot_id
        payload.setdefault("csrf_token", self.client.csrf_token)
        headers = {
            "accept": "*/*",
            "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
            "x-requested-with": "XMLHttpRequest",
        }
        response = self.client.post("lots/offer/save", payload, headers=headers)
        try:
            data = response.json()
        except ValueError as exc:
            raise RequestFailedError("FunPay did not return JSON for lots/offer/save") from exc
        if data.get("error"):
            raise FunPayError(data.get("msg") or "save_lot failed")
        return SaveLotResult(lot_id=lot_id, success=True, message=data.get("msg"))

    def delete_lot(self, lot_id: int) -> SaveLotResult:
        return self.save_lot(lot_id, {"deleted": "1"})

    def get_categories(self) -> list[Category]:
        response = self.client.get("/", raise_not_200=True)
        self.client.update_csrf_from_html(response.text)
        return [Category(**c) for c in parsers.parse_categories(response.text)]

    def get_subcategories(self, category_id: int) -> list[SubCategory]:
        response = self.client.get(f"catalog/{category_id}/", raise_not_200=True)
        self.client.update_csrf_from_html(response.text)
        return [SubCategory(**s) for s in parsers.parse_subcategories(response.text, category_id)]

    def raise_lots(self, lot_ids: list[int]) -> dict:
        if self.client.csrf_token is None:
            self.initialize()
        headers = {
            "accept": "*/*",
            "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
            "x-requested-with": "XMLHttpRequest",
        }
        payload = {
            "csrf_token": self.client.csrf_token,
            "ids[]": lot_ids,
        }
        response = self.client.post("lots/raise", payload, headers=headers)
        try:
            return response.json()
        except ValueError as exc:
            raise RequestFailedError("FunPay did not return JSON for lots/raise") from exc
