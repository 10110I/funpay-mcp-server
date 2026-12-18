"""Pydantic models exposed to MCP clients."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

OrderStatus = Literal["paid", "closed", "refunded", "unknown"]
Currency = Literal["RUB", "USD", "EUR"]


class Profile(BaseModel):
    id: int
    username: Optional[str] = None
    active_sales: Optional[int] = None
    active_purchases: Optional[int] = None


class UserProfile(BaseModel):
    id: int
    username: str
    status: Optional[str] = None
    avatar: Optional[str] = None
    banned: bool = False
    registration_date: Optional[str] = None


class Balance(BaseModel):
    total_rub: float
    available_rub: float
    total_usd: float
    available_usd: float
    total_eur: float
    available_eur: float


class Message(BaseModel):
    id: int
    text: Optional[str] = None
    chat_id: int | str
    chat_name: Optional[str] = None
    author: Optional[str] = None
    author_id: Optional[int] = None
    image_link: Optional[str] = None
    is_incoming: bool = False
    html: Optional[str] = None
    timestamp: Optional[str] = None


class ChatShortcut(BaseModel):
    id: int | str
    name: str
    last_message_text: Optional[str] = None
    last_message_author: Optional[str] = None
    last_message_date: Optional[str] = None
    unread_count: int = 0
    interlocutor_id: Optional[int] = None


class OrderShortcut(BaseModel):
    id: str
    description: str
    price: float
    currency: Currency = "RUB"
    buyer_username: str
    buyer_id: int
    chat_id: int | str
    status: OrderStatus
    date: Optional[str] = None
    game: Optional[int] = None
    server: Optional[int] = None
    side: Optional[int] = None
    amount: Optional[float] = None


class Order(BaseModel):
    id: str
    description: str
    price: float
    currency: Currency = "RUB"
    buyer_username: str
    buyer_id: int
    seller_username: Optional[str] = None
    seller_id: Optional[int] = None
    chat_id: int | str
    status: OrderStatus
    date: Optional[str] = None
    closed_date: Optional[str] = None
    amount: Optional[float] = None
    parameters: list[dict] = Field(default_factory=list)
    raw: dict = Field(default_factory=dict)


class LotFields(BaseModel):
    lot_id: int
    fields: dict


class LotShortcut(BaseModel):
    id: int
    server: Optional[str] = None
    description: str
    price: float
    currency: Currency = "RUB"
    amount: Optional[int] = None
    active: bool = True
    subcategory: Optional[str] = None
    subcategory_id: Optional[int] = None
    views: Optional[int] = None


class Category(BaseModel):
    id: int
    name: str
    game: Optional[str] = None
    subcategories: list["SubCategory"] = Field(default_factory=list)


class SubCategory(BaseModel):
    id: int
    name: str
    category_id: int
    type: Optional[str] = None


class SendMessageResult(BaseModel):
    message: Message
    chat_id: int | str
    request_id: Optional[str] = None
    replayed: bool = False


class RefundResult(BaseModel):
    order_id: str
    success: bool
    message: Optional[str] = None
    request_id: Optional[str] = None
    replayed: bool = False


class SaveLotResult(BaseModel):
    lot_id: int
    success: bool
    message: Optional[str] = None
    request_id: Optional[str] = None
    replayed: bool = False
