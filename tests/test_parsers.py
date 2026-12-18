"""Identity and conservative state handling using clearly synthetic order/lot fixtures."""

import pytest

from funpay_mcp.parsers import parse_lot_fields, parse_order_html


def html(order_id="FIXTURE1", status="Оплачен", price="10.00 ₽"):
    return (
        f'<main data-order-id="{order_id}"><h1 class="order-header">OFFLINE ORDER FIXTURE</h1>'
        f'<div class="order-info">{price}</div><div class="order-status">{status}</div>'
        '<div class="order-buyer" data-user-id="456"><div class="media-user-name">FIXTURE_BUYER</div></div>'
        '<div class="order-seller" data-user-id="123"><div class="media-user-name">FIXTURE_SELLER</div></div>'
        '<div data-node="42"></div></main>'
    )


def test_order_identity_and_parties_are_observed_not_supplied():
    result = parse_order_html(html(), "FIXTURE1")
    assert result["id"] == "FIXTURE1" and result["status"] == "paid"
    assert result["seller_id"] == 123 and result["buyer_id"] == 456
    assert result["price"] == 10 and result["chat_id"] == "42"
    with pytest.raises(ValueError):
        parse_order_html(html("OTHER"), "FIXTURE1")


@pytest.mark.parametrize(
    "status", ["Новый неизвестный статус", "Не оплачен", "Не выполнен", "Запрошен возврат", ""]
)
def test_unknown_or_negative_status_never_implies_completion(status):
    assert parse_order_html(html(status=status), "FIXTURE1")["status"] == "unknown"


@pytest.mark.parametrize("price", ["", "not money", "order number 123"])
def test_unrecognized_price_is_not_fabricated_as_zero(price):
    with pytest.raises(ValueError):
        parse_order_html(html(price=price), "FIXTURE1")


def test_lot_editor_identity_is_checked_and_csrf_is_excluded():
    source = (
        '<form action="/lots/offer/save"><input name="offer_id" value="12">'
        '<input name="csrf_token" value="FIXTURE_SECRET"><input name="price" value="10">'
        '<textarea name="description">OFFLINE FIXTURE</textarea>'
        '<input type="checkbox" name="unchecked" value="1"></form>'
    )
    fields = parse_lot_fields(source, lot_id=12)
    assert fields == {
        "offer_id": "12",
        "price": "10",
        "description": "OFFLINE FIXTURE",
        "unchecked": "0",
    }
    with pytest.raises(ValueError):
        parse_lot_fields(source, lot_id=999)


def test_lot_fields_are_current_control_state_not_a_form_submission():
    source = (
        '<form action="/lots/offer/save"><input name="offer_id" value="12">'
        '<input name="csrf_token" value="FIXTURE">'
        '<input type="checkbox" name="active" value="1">'
        '<input name="disabled_field" disabled>'
        '<input type="submit" name="delete" value="delete">'
        '<input type="radio" name="region" value="eu">'
        '<input type="radio" name="region" value="us" checked>'
        '<textarea name="description">OFFLINE FIXTURE</textarea></form>'
    )
    assert parse_lot_fields(source, lot_id=12) == {
        "offer_id": "12",
        "active": "0",
        "region": "us",
        "description": "OFFLINE FIXTURE",
    }
