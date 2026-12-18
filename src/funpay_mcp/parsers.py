"""Parsers for FunPay runner/ JSON responses and trade page HTML."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup


_BASE_URL = "https://funpay.com"


def _text(node):
    if node is None:
        return None
    return node.get_text(" ", strip=True) or None


def parse_runner_objects(objects: list[dict]) -> dict[str, list[dict]]:
    """Group runner/ response objects by type."""
    out: dict[str, list[dict]] = {}
    for obj in objects or []:
        t = obj.get("type")
        if t:
            out.setdefault(t, []).append(obj)
    return out


def parse_chat_bookmarks(objects: list[dict]) -> list[dict]:
    """Parse `chat_bookmarks` runner object -> list of chat shortcuts."""
    for obj in objects or []:
        if obj.get("type") != "chat_bookmarks":
            continue
        html = (obj.get("data") or {}).get("html") or ""
        if not html:
            return []
        soup = BeautifulSoup(html, "lxml")
        chats: list[dict] = []
        for node in soup.find_all("a", class_="contact-item"):
            cid_raw = node.get("data-id")
            try:
                chat_id = int(cid_raw) if cid_raw else 0
            except (TypeError, ValueError):
                chat_id = 0
            name = _text(node.find("div", class_="media-user-name"))
            if not name:
                name = _text(node.find("div", class_="contact-item-name")) or _text(node)
            last_text = _text(node.find("div", class_="contact-item-message"))
            last_date = _text(node.find("div", class_="contact-item-time"))
            unread = "unread" in (node.get("class") or [])
            last_msg_id_raw = node.get("data-node-msg") or node.get("data-user-msg")
            last_msg_id = (
                int(last_msg_id_raw) if last_msg_id_raw and last_msg_id_raw.isdigit() else None
            )
            chats.append(
                {
                    "id": chat_id,
                    "name": name or "",
                    "last_message_text": last_text,
                    "last_message_author": None,
                    "last_message_date": last_date,
                    "unread_count": 1 if unread else 0,
                    "interlocutor_id": None,
                    "tag": obj.get("tag"),
                    "last_message_id": last_msg_id,
                }
            )
        return chats
    return []


def parse_chat_history(objects: list[dict], self_id: int | None = None) -> dict[int, list[dict]]:
    """Parse `chat_node` runner objects -> {chat_id: [messages]}."""
    out: dict[int, list[dict]] = {}
    for obj in objects or []:
        if obj.get("type") != "chat_node":
            continue
        data = obj.get("data") or {}
        node = data.get("node") or {}
        chat_id = node.get("id") or obj.get("id")
        try:
            chat_id_int = int(chat_id) if chat_id is not None else 0
        except (TypeError, ValueError):
            chat_id_int = 0
        messages: list[dict] = []
        for raw in data.get("messages", []):
            msg_id = raw.get("id")
            author_id = raw.get("author")
            html = raw.get("html") or ""
            text = _extract_message_text(html, author_id)
            author_name = _extract_message_author(html)
            is_incoming = bool(self_id is not None and author_id not in (None, self_id))
            messages.append(
                {
                    "id": msg_id,
                    "text": text,
                    "chat_id": chat_id_int,
                    "author": author_name,
                    "author_id": author_id,
                    "is_incoming": is_incoming,
                    "image_link": _extract_image_link(html),
                    "timestamp": _extract_message_date(html),
                    "html": html,
                    "tag": obj.get("tag"),
                }
            )
        out[chat_id_int] = messages
    return out


def parse_orders_counters(objects: list[dict]) -> dict[str, int | None]:
    for obj in objects or []:
        if obj.get("type") != "orders_counters":
            continue
        data = obj.get("data") or {}
        return {
            "buyer": data.get("buyer"),
            "seller": data.get("seller"),
        }
    return {"buyer": None, "seller": None}


def _extract_message_text(html: str, author_id: int | None) -> str | None:
    if not html:
        return None
    soup = BeautifulSoup(html, "lxml")
    if author_id == 0:
        alert = soup.find("div", role="alert")
        if alert:
            return alert.get_text(" ", strip=True) or None
    text_node = soup.find("div", class_="chat-msg-text")
    if text_node:
        return text_node.get_text(" ", strip=True) or None
    return None


def _extract_message_author(html: str) -> str | None:
    if not html:
        return None
    soup = BeautifulSoup(html, "lxml")
    name_node = soup.find("div", class_="media-user-name")
    if not name_node:
        return None
    link = name_node.find("a")
    if link:
        return link.get_text(strip=True) or None
    label = name_node.find("span", class_=re.compile(r"label"))
    if label:
        return label.get_text(strip=True) or None
    return name_node.get_text(" ", strip=True) or None


def _extract_message_date(html: str) -> str | None:
    if not html:
        return None
    soup = BeautifulSoup(html, "lxml")
    date_node = soup.find("div", class_="chat-msg-date")
    if date_node:
        return date_node.get("title") or date_node.get_text(strip=True) or None
    return None


def _extract_image_link(html: str) -> str | None:
    if not html:
        return None
    soup = BeautifulSoup(html, "lxml")
    img = soup.find("a", class_="chat-img-link") or soup.find("a", class_="chat-img")
    if img and img.get("href"):
        href = img["href"]
        return href if href.startswith("http") else urljoin(_BASE_URL, href)
    return None


def parse_profile(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    app_m = re.search(r'data-app-data="([^"]+)"', html)
    user_id = None
    if app_m:
        raw = app_m.group(1).replace("&quot;", '"').replace("&amp;", "&")
        uid = re.search(r'"userId"\s*:\s*(\d+)', raw)
        if uid:
            user_id = int(uid.group(1))
    if user_id is None:
        m = re.search(r'<meta name="user-id" content="(\d+)">', html)
        if m:
            user_id = int(m.group(1))
    username = None
    name_node = soup.find("div", class_="user-link-name")
    if name_node:
        username = name_node.get_text(strip=True) or None
    return {"id": user_id, "username": username}


def parse_balance(html: str) -> dict:
    """Parse the FunPay balance page and return available / total per currency.

    FunPay's current ``/account/balance`` page renders the three currency
    balances (RUB, USD, EUR) inside a single ``balances-list`` block, each
    value wrapped in ``<span class="balances-value">…</span>`` and delimited
    by ``balances-delimiter`` spans. The new UI no longer distinguishes
    between ``total`` and ``available`` — only the withdrawable balance is
    shown — so the same number is mirrored into both fields for backwards
    compatibility with callers that still expect ``Balance.total_*`` and
    ``Balance.available_*``.
    """
    soup = BeautifulSoup(html, "lxml")
    list_node = soup.select_one("span.balances-list")
    if list_node:
        values: list[tuple[str, float]] = []
        for span in list_node.select("span.balances-value"):
            text = span.get_text(" ", strip=True)
            currency = _detect_currency(text)
            amount = _parse_balance_amount(text)
            values.append((currency, amount))
        rub = next((v for c, v in values if c == "RUB"), 0.0)
        usd = next((v for c, v in values if c == "USD"), 0.0)
        eur = next((v for c, v in values if c == "EUR"), 0.0)
        return {
            "total_rub": rub,
            "available_rub": rub,
            "total_usd": usd,
            "available_usd": usd,
            "total_eur": eur,
            "available_eur": eur,
        }
    raise ValueError("balance widget not found")


def parse_trade_page(html: str) -> tuple[str | None, list[dict], list[dict]]:
    soup = BeautifulSoup(html, "lxml")
    orders: list[dict] = []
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
        buyer_username = (
            _text(buyer_node.find("div", class_="media-user-name")) if buyer_node else ""
        )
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
        orders.append(
            {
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
            }
        )
    return None, orders, []


def parse_order_html(html: str, order_id: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    header = soup.select_one(".order-header")
    identity = soup.select_one("[data-order-id], input[name='order_id']")
    observed_id = None
    if identity:
        observed_id = identity.get("data-order-id") or identity.get("value")
    if observed_id is None and header:
        match = re.search(r"#([A-Za-z0-9]+)\b", header.get_text(" ", strip=True))
        observed_id = match.group(1) if match else None
    if observed_id != order_id or header is None or soup.select_one(".order-info") is None:
        raise ValueError("Expected order identity and structure were not found")
    description = _text(soup.find("h1", class_="order-header")) or ""
    price_node = soup.find("div", class_="order-info")
    price = 0.0
    currency = "RUB"
    price_match = None
    if price_node:
        text = price_node.get_text(" ", strip=True)
        price_match = re.search(r"(\d[\d\s.,]*)\s*(₽|руб|RUB|\$|USD|€|EUR)", text)
        if price_match:
            price = _parse_price(price_match.group(1))
            currency = _detect_currency(price_match.group(2))
    buyer_node = soup.find("div", class_="order-buyer")
    buyer_username = ""
    buyer_id = 0
    if buyer_node:
        buyer_username = _text(buyer_node.find("div", class_="media-user-name")) or ""
        buyer_id_raw = buyer_node.get("data-user-id")
        if buyer_id_raw and buyer_id_raw.isdigit():
            buyer_id = int(buyer_id_raw)
    if price_match is None:
        raise ValueError("Order price was not recognized")
    status = "unknown"
    status_node = soup.find("div", class_="order-status")
    if status_node:
        s = status_node.get_text(" ", strip=True).casefold()
        status = {
            "paid": "paid",
            "оплачен": "paid",
            "оплачено": "paid",
            "заказ оплачен": "paid",
            "closed": "closed",
            "выполнен": "closed",
            "заказ выполнен": "closed",
            "завершён": "closed",
            "завершен": "closed",
            "refunded": "refunded",
            "возврат": "refunded",
            "возврат выполнен": "refunded",
            "средства возвращены": "refunded",
            "деньги возвращены": "refunded",
        }.get(s, "unknown")
    seller = soup.select_one(".order-seller")
    seller_id = seller.get("data-user-id") if seller else None
    seller_name = _text(seller.select_one(".media-user-name")) if seller else None
    chat = soup.select_one("[data-node]")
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
        "seller_id": int(str(seller_id)) if seller_id and str(seller_id).isdigit() else None,
        "seller_username": seller_name,
        "chat_id": chat.get("data-node") if chat else "",
        "status": status,
        "parameters": params,
        "raw": {"html_length": len(html)},
    }


def parse_my_lots(html: str) -> list[dict]:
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
        amount_text = _text(node.find("div", class_="tc-amount"))
        sub_node = node.find("div", class_="tc-subcategory")
        lots.append(
            {
                "id": lot_id,
                "description": desc,
                "price": _parse_price(price_text),
                "currency": _detect_currency(price_text),
                "amount": _parse_amount(amount_text) if amount_text else None,
                "subcategory": _text(sub_node),
                "subcategory_id": None,
                "active": "tc-status-active" in (node.get("class") or []),
            }
        )
    return lots


def parse_categories(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    games: dict[int, dict] = {}
    for title in soup.select(".game-title[data-id]"):
        raw_id = str(title.get("data-id", ""))
        if not raw_id.isdigit() or int(raw_id) <= 0:
            continue
        game_id = int(raw_id)
        # Never walk into the next game's links or global navigation.
        container = title.find_parent(class_="promo-game-item") or title.parent
        if container is None:
            continue
        links = container.select(f"ul[data-id='{game_id}'] a[href]")
        if not links:
            continue
        game = games.setdefault(
            game_id,
            {"id": game_id, "name": _text(title) or "", "game": _text(title), "subcategories": []},
        )
        seen = {(sub["type"], sub["id"]) for sub in game["subcategories"]}
        for link in links:
            parts = urlsplit(urljoin(_BASE_URL, str(link["href"])))
            match = re.fullmatch(r"/(lots|chips)/(\d+)/?", parts.path)
            if parts.scheme != "https" or parts.netloc != "funpay.com" or not match:
                continue
            kind, sub_id = match.group(1), int(match.group(2))
            if sub_id <= 0 or (kind, sub_id) in seen:
                continue
            seen.add((kind, sub_id))
            game["subcategories"].append(
                {"id": sub_id, "name": _text(link) or "", "category_id": game_id, "type": kind}
            )
    return [game for game in games.values() if game["subcategories"]]


def parse_subcategories(html: str, category_id: int) -> list[dict]:
    for game in parse_categories(html):
        if game["id"] == category_id:
            return game["subcategories"]
    return []


def parse_lot_fields(html: str, lot_id: int | None = None) -> dict:
    if not html.strip():
        return {}
    soup = BeautifulSoup(html, "lxml")
    fields = {}
    forms = [
        form
        for form in soup.find_all("form")
        if re.search(r"/lots/offer/(save|edit)", str(form.get("action", "")))
    ]
    if len(forms) != 1:
        raise ValueError("Expected lot editor form was not found")
    for form in forms:
        identity = form.select_one("input[name='offer_id'], input[name='id']")
        if lot_id is not None and (identity is None or str(identity.get("value")) != str(lot_id)):
            raise ValueError("Lot editor identity does not match the requested lot")
        for inp in form.find_all(["input", "textarea", "select"]):
            name = inp.get("name")
            if (
                not name
                or inp.has_attr("disabled")
                or name in ("csrf_token", "csrf-token", "golden_key", "PHPSESSID")
            ):
                continue
            if inp.name == "input":
                kind = str(inp.get("type", "text")).lower()
                if kind in ("submit", "button", "image", "reset", "file"):
                    continue
                if kind == "checkbox":
                    # These are observed control states, not a browser submission.
                    # Preserve unchecked controls so they can be enabled and verified.
                    fields[name] = inp.get("value", "on") if inp.has_attr("checked") else "0"
                elif kind != "radio" or inp.has_attr("checked"):
                    fields[name] = inp.get("value", "")
            elif inp.name == "textarea":
                fields[name] = inp.get_text()
            elif inp.name == "select":
                opt = inp.find("option", selected=True) or inp.find("option")
                fields[name] = opt.get("value", "") if opt else ""
    return fields


def _parse_price(text: str) -> float:
    cleaned = re.sub(r"[^\d.,]", "", text).replace(",", ".")
    parts = cleaned.split(".")
    if len(parts) > 1:
        cleaned = "".join(parts[:-1]) + "." + parts[-1]
    return float(cleaned) if cleaned else 0.0


def _parse_balance_amount(text: str) -> float:
    """Extract the numeric amount from a balances-value span like ``"0.54 ₽"``.

    Falls back to ``0.0`` when the span has no digits (e.g. an empty cell)
    instead of raising — the surrounding parser will already report missing
    widgets separately, and a malformed single value should not abort the
    whole ``get_balance()`` call.
    """
    cleaned = re.sub(r"[^\d.,]", "", text).replace(",", ".").strip()
    if not cleaned:
        return 0.0
    parts = cleaned.split(".")
    if len(parts) > 1:
        cleaned = "".join(parts[:-1]) + "." + parts[-1]
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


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
    return {"paid": "paid", "closed": "closed", "refunded": "refunded"}.get(status_class, "unknown")
