"""HTML parsers for FunPay pages. Each parser returns plain dicts; the wrapper
turns them into Pydantic models.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup


_BASE_URL = "https://funpay.com"


def _text(node):
    if node is None:
        return None
    return node.get_text(" ", strip=True) or None


def _extract_app_data(soup: BeautifulSoup) -> dict[str, Any]:
    node = soup.find(attrs={"data-app-data": True})
    if not node:
        return {}
    raw = (node.get("data-app-data") or "").replace("&quot;", '"').replace("&amp;", "&")
    out: dict[str, Any] = {}
    uid_m = re.search(r'"userId"\s*:\s*(\d+)', raw)
    if uid_m:
        out["user_id"] = int(uid_m.group(1))
    for key in ("csrf-token", "csrfToken", "csrf_token"):
        m = re.search(rf'"{key}"\s*:\s*"([^"]+)"', raw)
        if m:
            out["csrf_token"] = m.group(1)
            break
    return out


def parse_profile(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    app = _extract_app_data(soup)
    user_id = app.get("user_id")
    username = None
    if user_id is None:
        m = re.search(r'<meta name="user-id" content="(\d+)">', html)
        if m:
            user_id = int(m.group(1))
    name_node = soup.find("div", class_="user-link-name")
    if name_node:
        text = name_node.get_text(strip=True)
        if text:
            username = text
    active_sales = None
    active_purchases = None
    sales_link = soup.find("a", href=re.compile(r"/orders/trade"))
    if sales_link:
        counter = sales_link.find("span", class_="counter")
        if counter and counter.text.strip().isdigit():
            active_sales = int(counter.text.strip())
    buy_link = soup.find("a", href=re.compile(r"/orders/buy"))
    if buy_link:
        counter = buy_link.find("span", class_="counter")
        if counter and counter.text.strip().isdigit():
            active_purchases = int(counter.text.strip())
    return {
        "id": user_id,
        "username": username,
        "active_sales": active_sales,
        "active_purchases": active_purchases,
    }


def parse_user_profile(html: str, user_id: int) -> dict:
    soup = BeautifulSoup(html, "lxml")
    name_node = soup.find("span", class_="mr4")
    username = _text(name_node) or ""
    status_node = soup.find("span", class_="media-user-status")
    status = _text(status_node)
    avatar = ""
    avatar_div = soup.find("div", class_="avatar-photo")
    if avatar_div and avatar_div.get("style"):
        m = re.search(r"url\(([^)]+)\)", avatar_div["style"])
        if m:
            raw = m.group(1).strip().strip("' '")
            if raw.startswith("http"):
                avatar = raw
            else:
                avatar = urljoin(_BASE_URL, raw)
    banned = bool(soup.find("span", class_="label-danger"))
    reg_date = None
    reg_node = soup.find("div", class_="media-user-info")
    if reg_node:
        for line in reg_node.get_text("\n", strip=True).splitlines():
            if "Регистрация" in line or "Registration" in line:
                reg_date = line.split(":", 1)[-1].strip() or None
                break
    return {
        "id": user_id,
        "username": username,
        "status": status,
        "avatar": avatar or None,
        "banned": banned,
        "registration_date": reg_date,
    }


def parse_balance(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    badge = soup.find(class_=re.compile(r"badge-balance"))
    if not badge:
        badge = soup.find("span", class_="balance")
    if not badge:
        sel = soup.find("select", {"name": "method"})
        if sel:
            return {
                "total_rub": float(sel["data-balance-total-rub"]),
                "available_rub": float(sel["data-balance-rub"]),
                "total_usd": float(sel["data-balance-total-usd"]),
                "available_usd": float(sel["data-balance-usd"]),
                "total_eur": float(sel["data-balance-total-eur"]),
                "available_eur": float(sel["data-balance-eur"]),
            }
        raise ValueError("balance widget not found; golden_key invalid?")
    text = badge.get_text(" ", strip=True)
    m = re.search(r"([\d.,]+)", text)
    if not m:
        raise ValueError("balance number not parsed")
    value = float(m.group(1).replace(",", "."))
    if "₽" in text or "руб" in text.lower() or "rub" in text.lower():
        return {
            "total_rub": value, "available_rub": value,
            "total_usd": 0.0, "available_usd": 0.0,
            "total_eur": 0.0, "available_eur": 0.0,
        }
    if "$" in text or "usd" in text.lower():
        return {
            "total_rub": 0.0, "available_rub": 0.0,
            "total_usd": value, "available_usd": value,
            "total_eur": 0.0, "available_eur": 0.0,
        }
    if "€" in text or "eur" in text.lower():
        return {
            "total_rub": 0.0, "available_rub": 0.0,
            "total_usd": 0.0, "available_usd": 0.0,
            "total_eur": value, "available_eur": value,
        }
    return {
        "total_rub": value, "available_rub": value,
        "total_usd": 0.0, "available_usd": 0.0,
        "total_eur": 0.0, "available_eur": 0.0,
    }


def parse_chat_history(payload) -> list:
    if not payload:
        return []
    if isinstance(payload, str):
        s = payload.strip()
        if s.startswith("{"):
            try:
                import json
                data = json.loads(s)
            except ValueError:
                soup = BeautifulSoup(payload, "lxml")
                return _parse_chat_history_html(soup)
        else:
            soup = BeautifulSoup(payload, "lxml")
            return _parse_chat_history_html(soup)
    else:
        data = payload
    messages = []
    chat = data.get("chat", data) if isinstance(data, dict) else {}
    node = chat.get("node", {}) if isinstance(chat, dict) else {}
    chat_id = node.get("id") if isinstance(node, dict) else None
    raw_msgs = chat.get("messages", []) if isinstance(chat, dict) else []
    for raw in raw_msgs:
        if not isinstance(raw, dict):
            continue
        try:
            msg_id = int(raw.get("id") or 0)
        except (TypeError, ValueError):
            continue
        text = raw.get("text") or raw.get("message")
        author = raw.get("author") or raw.get("authorName") or raw.get("username")
        author_id = raw.get("author_id") or raw.get("userId") or raw.get("user_id")
        try:
            author_id = int(author_id) if author_id is not None else None
        except (TypeError, ValueError):
            author_id = None
        image_link = raw.get("image") or raw.get("imageLink")
        timestamp = raw.get("time") or raw.get("timestamp") or raw.get("date")
        incoming = raw.get("incoming")
        if incoming is None:
            incoming = bool(raw.get("isIncoming"))
        messages.append({
            "id": msg_id,
            "text": text,
            "chat_id": chat_id,
            "author": author,
            "author_id": author_id,
            "image_link": image_link,
            "html": None,
            "timestamp": timestamp,
            "is_incoming": bool(incoming),
        })
    return messages


def _parse_chat_history_html(soup) -> list:
    messages = []
    for node in soup.find_all("div", class_="chat-msg"):
        msg_id_raw = node.get("data-msg-id") or node.get("id", "").lstrip("message-")
        try:
            msg_id = int(msg_id_raw)
        except (TypeError, ValueError):
            continue
        text_node = node.find("div", class_="chat-msg-text")
        text = _text(text_node)
        author_node = node.find("div", class_="chat-msg-author")
        author = _text(author_node)
        author_id_raw = author_node.get("data-user-id") if author_node else None
        author_id = int(author_id_raw) if author_id_raw and author_id_raw.isdigit() else None
        chat_link = node.find_parent("div", class_="chat")
        chat_id = None
        if chat_link:
            cid = chat_link.get("data-node")
            try:
                chat_id = int(cid) if cid else None
            except ValueError:
                chat_id = cid
        img = node.find("a", class_="chat-img")
        image_link = urljoin(_BASE_URL, img["href"]) if img and img.get("href") else None
        messages.append({
            "id": msg_id,
            "text": text,
            "chat_id": chat_id,
            "author": author,
            "author_id": author_id,
            "image_link": image_link,
            "html": str(node),
            "timestamp": None,
            "is_incoming": False,
        })
    return messages


def parse_chats(html: str) -> list:
    soup = BeautifulSoup(html, "lxml")
    chats = []
    for node in soup.find_all("a", class_="contact-item"):
        cid_raw = node.get("data-id") or node.get("data-node")
        if not cid_raw:
            href = node.get("href", "")
            m = re.search(r"node=(\d+)", href)
            if m:
                cid_raw = m.group(1)
        try:
            chat_id = int(cid_raw) if cid_raw else 0
        except (TypeError, ValueError):
            chat_id = 0
        name = _text(node.find("div", class_="media-user-name"))
        if not name:
            name = _text(node.find("div", class_="contact-item-name")) or _text(node)
        last_text = _text(node.find("div", class_="contact-item-message"))
        last_date = _text(node.find("div", class_="contact-item-time"))
        counter = node.find(class_=re.compile(r"counter|unread"))
        unread = 0
        if counter and counter.get_text(strip=True).isdigit():
            unread = int(counter.get_text(strip=True))
        last_msg_id_raw = node.get("data-node-msg") or node.get("data-user-msg")
        last_msg_id = int(last_msg_id_raw) if last_msg_id_raw and last_msg_id_raw.isdigit() else None
        chats.append({
            "id": chat_id,
            "name": name or "",
            "last_message_text": last_text,
            "last_message_author": None,
            "last_message_date": last_date,
            "unread_count": unread,
            "interlocutor_id": None,
        })
    return chats


def parse_orders(html: str) -> tuple:
    soup = BeautifulSoup(html, "lxml")
    orders = []
    for node in soup.find_all("a", class_="tc-item"):
        href = node.get("href", "")
        if "/orders/" in href:
            order_id = href.rsplit("/", 2)[-2] if href.endswith("/") else href.rsplit("/", 1)[-1]
        else:
            order_id = href.rsplit("#", 1)[-1].lstrip("#")
        if not order_id:
            continue
        desc_node = node.find("div", class_="order-desc")
        description = _text(desc_node) or _text(node.find("div", class_="tc-item-text"))
        price_node = node.find("div", class_="tc-price")
        price_text = _text(price_node) or "0"
        price = _parse_price(price_text)
        currency = _detect_currency(price_text)
        buyer_node = node.find("div", class_="tc-user")
        buyer_username = _text(buyer_node.find("div", class_="media-user-name")) if buyer_node else ""
        buyer_id_raw = buyer_node.get("data-user-id") if buyer_node else None
        buyer_id = int(buyer_id_raw) if buyer_id_raw and buyer_id_raw.isdigit() else 0
        status_class = ""
        for cls in node.get("class", []):
            if cls.startswith("tc-status-"):
                status_class = cls.replace("tc-status-", "")
        status = _map_status(status_class)
        date_node = node.find("div", class_="tc-date")
        date = _text(date_node)
        amount_node = node.find("div", class_="tc-amount")
        amount_text = _text(amount_node) if amount_node else None
        amount = _parse_amount(amount_text) if amount_text else None
        orders.append({
            "id": order_id,
            "description": description or "",
            "price": price,
            "currency": currency,
            "buyer_username": buyer_username or "",
            "buyer_id": buyer_id,
            "chat_id": node.get("data-node", ""),
            "status": status,
            "date": date,
            "amount": amount,
        })
    return None, orders, []


def parse_order(html: str, order_id: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    description = _text(soup.find("h1", class_="order-header")) or ""
    price_node = soup.find("div", class_="order-info")
    price = 0.0
    currency = "RUB"
    if price_node:
        text = price_node.get_text(" ", strip=True)
        m = re.search(r"([\d.,]+)\s*(₽|руб|RUB|USD|€|EUR)", text)
        if m:
            price = _parse_price(m.group(1))
            currency = _detect_currency(m.group(2))
    buyer_node = soup.find("div", class_="order-buyer")
    buyer_username = ""
    buyer_id = 0
    if buyer_node:
        buyer_username = _text(buyer_node.find("div", class_="media-user-name")) or ""
        buyer_id_raw = buyer_node.get("data-user-id")
        if buyer_id_raw and buyer_id_raw.isdigit():
            buyer_id = int(buyer_id_raw)
    status = "closed"
    status_node = soup.find("div", class_="order-status")
    if status_node:
        s = status_node.get_text(strip=True).lower()
        if "выполнен" in s or "заверш" in s:
            status = "closed"
        if "оплач" in s:
            status = "paid"
        if "возврат" in s:
            status = "refunded"
    params = []
    for row in soup.find_all("div", class_="order-params-row"):
        label = _text(row.find("div", class_="order-params-label"))
        value = _text(row.find("div", class_="order-params-value"))
        if label and value:
            params.append({"name": label, "value": value})
    return {
        "id": order_id,
        "description": description,
        "price": price,
        "currency": currency,
        "buyer_username": buyer_username,
        "buyer_id": buyer_id,
        "chat_id": "",
        "status": status,
        "parameters": params,
        "raw": {"html_length": len(html)},
    }


def parse_my_lots(html: str) -> list:
    soup = BeautifulSoup(html, "lxml")
    lots = []
    for node in soup.find_all("a", class_="tc-item"):
        lot_id_raw = node.get("data-lot") or node.get("href", "").rsplit("/", 1)[-1]
        try:
            lot_id = int(lot_id_raw)
        except (TypeError, ValueError):
            continue
        desc = _text(node.find("div", class_="tc-item-text")) or ""
        price_text = _text(node.find("div", class_="tc-price")) or "0"
        price = _parse_price(price_text)
        currency = _detect_currency(price_text)
        amount_text = _text(node.find("div", class_="tc-amount"))
        amount = _parse_amount(amount_text) if amount_text else None
        views_text = _text(node.find("div", class_="tc-views"))
        views = int(views_text) if views_text and views_text.isdigit() else None
        sub_node = node.find("div", class_="tc-subcategory")
        subcategory = _text(sub_node)
        sub_id_raw = sub_node.get("data-subcategory") if sub_node else None
        sub_id = int(sub_id_raw) if sub_id_raw and sub_id_raw.isdigit() else None
        active = "tc-status-active" in (node.get("class") or [])
        lots.append({
            "id": lot_id,
            "description": desc,
            "price": price,
            "currency": currency,
            "amount": amount,
            "views": views,
            "subcategory": subcategory,
            "subcategory_id": sub_id,
            "active": active,
        })
    return lots


def parse_categories(html: str) -> list:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for game_node in soup.find_all("div", class_="game-title"):
        game = _text(game_node)
        subcats = []
        for sub_node in game_node.find_all_next("a", class_="subcategory", limit=200):
            parent = sub_node.find_parent("div", class_="game-title")
            if parent and parent != game_node:
                break
            sub_id_raw = sub_node.get("data-id") or sub_node.get("href", "").rsplit("/", 1)[-1]
            try:
                sub_id = int(sub_id_raw)
            except (TypeError, ValueError):
                continue
            subcats.append({"id": sub_id, "name": _text(sub_node) or "", "category_id": 0, "type": None})
        if subcats:
            out.append({"id": 0, "name": game or "", "game": game, "subcategories": subcats})
    return out


def parse_subcategories(html: str, category_id: int) -> list:
    soup = BeautifulSoup(html, "lxml")
    result = []
    for sub_node in soup.find_all("a", class_="subcategory"):
        sub_id_raw = sub_node.get("data-id") or sub_node.get("href", "").rsplit("/", 1)[-1]
        try:
            sub_id = int(sub_id_raw)
        except (TypeError, ValueError):
            continue
        result.append({"id": sub_id, "name": _text(sub_node) or "", "category_id": category_id, "type": None})
    return result


def parse_lot_fields(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    fields = {}
    for form in soup.find_all("form"):
        for inp in form.find_all(["input", "textarea", "select"]):
            name = inp.get("name")
            if not name:
                continue
            if inp.name == "input":
                fields[name] = inp.get("value", "")
            elif inp.name == "textarea":
                fields[name] = inp.get_text()
            elif inp.name == "select":
                opt = inp.find("option", selected=True) or inp.find("option")
                fields[name] = opt.get("value", "") if opt else ""
    lot_id_input = soup.find("input", {"name": "offer_id"})
    if lot_id_input and lot_id_input.get("value", "").isdigit():
        fields["lot_id"] = int(lot_id_input["value"])
    return fields


def _parse_price(text: str) -> float:
    cleaned = re.sub(r"[^\d.,]", "", text).replace(",", ".")
    parts = cleaned.split(".")
    if len(parts) > 1:
        cleaned = "".join(parts[:-1]) + "." + parts[-1]
    return float(cleaned) if cleaned else 0.0


def _parse_amount(text: str):
    m = re.search(r"(\d+(?:[.,]\d+)?)", text)
    if not m:
        return None
    return float(m.group(1).replace(",", "."))


def _detect_currency(text: str) -> str:
    if "₽" in text or "руб" in text.lower() or "rub" in text.lower():
        return "RUB"
    if "$" in text or "usd" in text.lower():
        return "USD"
    if "€" in text or "eur" in text.lower():
        return "EUR"
    return "RUB"


def _map_status(status_class: str) -> str:
    mapping = {
        "paid": "paid",
        "closed": "closed",
        "refunded": "refunded",
    }
    return mapping.get(status_class, "closed")
