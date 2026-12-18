"""Account facade with default-deny writes and independently verified receipts.

The web protocol is unofficial. Offline fixtures prove failure handling, not that
an authenticated FunPay account accepts every request shape.
"""

from __future__ import annotations

import math
import re
from typing import Any, Callable

from . import parsers
from .client import FunPayClient, FunPayError, OperationDeniedError, OperationUncertainError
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
from .safety import MutationJournal, MutationPolicy


def _positive(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _order_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", value):
        raise ValueError("order_id must be 1-64 alphanumeric characters")
    return value


def _chat_id(value: int | str) -> int | str:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value):
        return int(value)
    raise ValueError("chat_id must be a canonical positive numeric ID; aliases are not verified")


def _field(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float, str)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("lot values must be finite")
        return str(value)
    raise ValueError("lot fields must contain scalar strings, numbers or booleans")


class FunPayAccount:
    def __init__(
        self,
        client: FunPayClient,
        *,
        policy: MutationPolicy | None = None,
        journal: MutationJournal | None = None,
    ) -> None:
        self.client = client
        self.policy = policy or MutationPolicy()
        self.journal = journal or MutationJournal()

    def initialize(self) -> Profile:
        user_id, username, _ = self.client.initialize()
        return Profile(id=user_id, username=username)

    def get_me(self) -> Profile:
        return self.initialize()

    def get_user(self, user_id: int) -> UserProfile:
        _positive(user_id, "user_id")
        response = self.client.get(f"users/{user_id}/", raise_not_200=True)
        data = parsers.parse_profile(response.text)
        if not data.get("username"):
            raise FunPayError("Requested public profile was not recognized")
        return UserProfile(id=user_id, username=data["username"])

    def get_balance(self) -> Balance:
        self.client.ensure_initialized()
        response = self.client.get("account/balance", raise_not_200=True)
        return Balance(**parsers.parse_balance(response.text))

    def get_chats(self) -> list[ChatShortcut]:
        self.client.ensure_initialized()
        objects = self.client.runner(
            [{"type": "chat_bookmarks", "id": self.client.id, "tag": "00000000", "data": False}]
        )
        raw = parsers.parse_chat_bookmarks(objects)
        return [
            ChatShortcut(**{k: v for k, v in c.items() if k in ChatShortcut.model_fields})
            for c in raw
        ]

    def get_chat_history(
        self, chat_id: int | str, last_message_id: int | None = None
    ) -> list[Message]:
        chat_id = _chat_id(chat_id)
        if last_message_id is not None and (
            isinstance(last_message_id, bool) or last_message_id < 0
        ):
            raise ValueError("last_message_id must be nonnegative")
        self.client.ensure_initialized()
        objects = self.client.runner(
            [
                {
                    "type": "chat_node",
                    "id": chat_id,
                    "tag": "00000000",
                    "data": {
                        "node": chat_id,
                        "last_message": -1 if last_message_id is None else last_message_id,
                        "content": "",
                    },
                }
            ]
        )
        history = parsers.parse_chat_history(objects, self_id=self.client.id)
        return [
            Message(**{k: v for k, v in msg.items() if k in Message.model_fields})
            for msg in history.get(chat_id, [])
        ]

    def get_chats_histories(self, chat_ids: list[int]) -> dict[int, list[Message]]:
        if not 1 <= len(chat_ids) <= 100:
            raise ValueError("provide 1-100 chat IDs")
        chat_ids = list(dict.fromkeys(_positive(cid, "chat_id") for cid in chat_ids))
        self.client.ensure_initialized()
        objects = [
            {
                "type": "chat_node",
                "id": cid,
                "tag": "00000000",
                "data": {"node": cid, "last_message": -1, "content": ""},
            }
            for cid in chat_ids
        ]
        history = parsers.parse_chat_history(self.client.runner(objects), self_id=self.client.id)
        return {
            cid: [
                Message(**{k: v for k, v in msg.items() if k in Message.model_fields})
                for msg in history.get(cid, [])
            ]
            for cid in chat_ids
        }

    def get_orders_counters(self) -> dict:
        self.client.ensure_initialized()
        objects = self.client.runner(
            [{"type": "orders_counters", "id": self.client.id, "tag": "00000000", "data": False}]
        )
        return parsers.parse_orders_counters(objects)

    def get_sales(
        self,
        include_paid: bool = True,
        include_closed: bool = True,
        include_refunded: bool = True,
        limit: int = 100,
    ) -> list[OrderShortcut]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        self.client.ensure_initialized()
        params = {
            f"exclude_{state}": 1
            for state, include in (
                ("paid", include_paid),
                ("closed", include_closed),
                ("refunded", include_refunded),
            )
            if not include
        }
        response = self.client.get("orders/trade", params=params, raise_not_200=True)
        _, orders, _ = parsers.parse_trade_page(response.text)
        return [OrderShortcut(**row) for row in orders[:limit]]

    def get_order(self, order_id: str) -> Order:
        _order_id(order_id)
        self.client.ensure_initialized()
        response = self.client.get(f"orders/{order_id}/", raise_not_200=True)
        return Order(**parsers.parse_order_html(response.text, order_id))

    def get_my_lots(self, subcategory_id: int) -> list[LotShortcut]:
        _positive(subcategory_id, "subcategory_id")
        self.client.ensure_initialized()
        response = self.client.get(
            "lots/my", params={"subcategory": subcategory_id}, raise_not_200=True
        )
        return [LotShortcut(**row) for row in parsers.parse_my_lots(response.text)]

    def get_lot_fields(self, lot_id: int) -> LotFields:
        _positive(lot_id, "lot_id")
        self.client.ensure_initialized()
        response = self.client.get(f"lots/offer/edit/{lot_id}", raise_not_200=True)
        fields = parsers.parse_lot_fields(response.text, lot_id=lot_id)
        if not fields:
            raise FunPayError("The requested lot editor was not recognized")
        return LotFields(lot_id=lot_id, fields=fields)

    def get_categories(self) -> list[Category]:
        response = self.client.get("", raise_not_200=True)
        rows = parsers.parse_categories(response.text)
        if not rows:
            raise FunPayError(
                "FunPay catalog was not recognized; this is not proof of an empty catalog"
            )
        return [Category(**row) for row in rows]

    def get_subcategories(self, category_id: int) -> list[SubCategory]:
        _positive(category_id, "category_id")
        for category in self.get_categories():
            if category.id == category_id:
                return category.subcategories
        raise FunPayError("Category is absent from the current parsed catalog")

    def _write(self, operation: str, request_id: str, payload: dict, perform: Callable[[], dict]):
        self.client.ensure_initialized()
        if self.client.id is None:
            raise OperationDeniedError("Verified account identity is required")
        return self.journal.run(self.client.id, request_id, operation, payload, perform)

    def _dispatch(self, body: dict) -> list[dict]:
        body = {**body, "csrf_token": self.client.csrf_token}
        objects = self.client.runner([], request=body)
        for obj in objects:
            if obj.get("type") == body["type"] and isinstance(obj.get("data"), dict):
                if obj["data"].get("error"):
                    raise FunPayError("FunPay rejected the mutation")
        return objects

    def send_message(
        self,
        chat_id: int | str,
        text: str,
        interlocutor_id: int | None = None,
        *,
        request_id: str | None = None,
    ) -> SendMessageResult:
        self.policy.check("send_message", request_id)
        chat_id = _chat_id(chat_id)
        if not isinstance(text, str) or not text.strip() or len(text) > 20000:
            raise ValueError("text must contain 1-20000 characters")
        if interlocutor_id is not None:
            _positive(interlocutor_id, "interlocutor_id")
        payload = {"chat_id": chat_id, "text": text, "interlocutor_id": interlocutor_id}

        def perform():
            body = {"type": "chat_message", "node": chat_id, "content": text}
            if interlocutor_id is not None:
                body["interlocutor_id"] = interlocutor_id
            objects = self._dispatch(body)
            ids = set()
            for obj in objects:
                data = obj.get("data")
                if obj.get("type") == "chat_message" and isinstance(data, dict):
                    mid = data.get("id")
                    if isinstance(mid, int) and not isinstance(mid, bool) and mid > 0:
                        ids.add(mid)
            if len(ids) != 1:
                raise OperationUncertainError("No unique positive message acknowledgement")
            mid = ids.pop()
            for msg in self.get_chat_history(chat_id):
                if (
                    msg.id == mid
                    and str(msg.chat_id) == str(chat_id)
                    and msg.text == text
                    and msg.author_id == self.client.id
                    and not msg.is_incoming
                ):
                    return SendMessageResult(message=msg, chat_id=chat_id).model_dump(mode="json")
            raise OperationUncertainError(
                "Message was not independently verified in the target chat"
            )

        data, replayed = self._write("send_message", request_id, payload, perform)
        return SendMessageResult(**{**data, "request_id": request_id, "replayed": replayed})

    def refund(
        self, order_id: str, *, request_id: str | None = None, confirmation: str | None = None
    ) -> RefundResult:
        self.policy.check("refund", request_id, confirmation, order_id)
        _order_id(order_id)

        def perform():
            before = self.get_order(order_id)
            if before.status != "paid" or before.seller_id != self.client.id:
                raise OperationDeniedError(
                    "Only a verified paid sale of the configured account can be refunded"
                )
            self._dispatch({"type": "order_refund", "id": order_id})
            after = self.get_order(order_id)
            if (
                after.id != order_id
                or after.status != "refunded"
                or after.seller_id != self.client.id
            ):
                raise OperationUncertainError("Refund was not independently verified")
            return RefundResult(order_id=order_id, success=True).model_dump(mode="json")

        data, replayed = self._write("refund", request_id, {"order_id": order_id}, perform)
        return RefundResult(**{**data, "request_id": request_id, "replayed": replayed})

    def _save(self, operation: str, lot_id: int, fields: dict, request_id: str) -> SaveLotResult:
        def perform():
            before = self.get_lot_fields(lot_id)
            if operation == "save_lot" and not fields.keys() <= before.fields.keys():
                raise OperationDeniedError(
                    "Only fields of the exact existing lot editor may be patched"
                )
            self._dispatch({"type": "lot_save", "offer_id": lot_id, "fields": fields})
            after = self.get_lot_fields(lot_id)
            if after.lot_id != lot_id or any(
                _field(after.fields.get(k)) != v for k, v in fields.items()
            ):
                raise OperationUncertainError("Lot mutation was not independently verified")
            return SaveLotResult(lot_id=lot_id, success=True).model_dump(mode="json")

        data, replayed = self._write(
            operation, request_id, {"lot_id": lot_id, "fields": fields}, perform
        )
        return SaveLotResult(**{**data, "request_id": request_id, "replayed": replayed})

    def save_lot(
        self, lot_id: int, fields: dict[str, Any], *, request_id: str | None = None
    ) -> SaveLotResult:
        self.policy.check("save_lot", request_id)
        _positive(lot_id, "lot_id")
        reserved = {
            "deleted",
            "offer_id",
            "lot_id",
            "id",
            "node_id",
            "user_id",
            "csrf_token",
            "subcategory_id",
        }
        if not fields or fields.keys() & reserved or any(not isinstance(k, str) for k in fields):
            raise ValueError(
                "provide editable fields only; identity, CSRF and deletion flags are forbidden"
            )
        fields = {k: _field(v) for k, v in fields.items()}
        return self._save("save_lot", lot_id, fields, request_id)

    def delete_lot(
        self, lot_id: int, *, request_id: str | None = None, confirmation: str | None = None
    ) -> SaveLotResult:
        self.policy.check("delete_lot", request_id, confirmation, lot_id)
        _positive(lot_id, "lot_id")
        return self._save("delete_lot", lot_id, {"deleted": "1"}, request_id)

    def raise_lots(self, lot_ids: list[int]) -> dict:
        raise OperationDeniedError(
            "raise_lots has no verified read-back contract and is unavailable"
        )

    def get_operation_status(self, request_id: str) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", request_id):
            raise ValueError("invalid request_id")
        self.client.ensure_initialized()
        return self.journal.status(self.client.id, request_id)
