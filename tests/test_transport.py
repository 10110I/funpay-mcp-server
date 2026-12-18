"""HTTP boundaries tested with in-memory responses, never a remote account."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from funpay_mcp.client import FunPayClient, FunPayError, RequestFailedError, UnauthorizedError


def client():
    obj = FunPayClient("OFFLINE_FIXTURE_NOT_A_REAL_KEY")
    obj._min_interval = 0
    return obj


def test_redirect_is_never_followed(monkeypatch):
    obj = client()
    get = Mock(
        return_value=SimpleNamespace(
            status_code=302, text="PRIVATE_FIXTURE", headers={"Location": "https://example.invalid"}
        )
    )
    monkeypatch.setattr(obj.session, "get", get)
    with pytest.raises(RequestFailedError) as exc:
        obj.get("account/balance", raise_not_200=True)
    assert get.call_args.kwargs["allow_redirects"] is False
    assert "PRIVATE_FIXTURE" not in str(exc.value)
    get.assert_called_once()


def test_transport_errors_do_not_expose_credentials_or_payload(monkeypatch):
    obj = client()
    monkeypatch.setattr(obj.session, "post", Mock(side_effect=requests.Timeout("PRIVATE_FIXTURE")))
    with pytest.raises(RequestFailedError) as exc:
        obj.post("runner/", {"PRIVATE_FIXTURE": "BODY"})
    assert "PRIVATE_FIXTURE" not in str(exc.value)
    assert obj.session.trust_env is False


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500])
def test_http_error_does_not_copy_remote_body(monkeypatch, status):
    obj = client()
    monkeypatch.setattr(
        obj.session,
        "get",
        Mock(
            return_value=SimpleNamespace(
                status_code=status, text="PRIVATE_FIXTURE_BODY", headers={}
            )
        ),
    )
    with pytest.raises(FunPayError) as exc:
        obj.get("", raise_not_200=True)
    assert "PRIVATE_FIXTURE" not in str(exc.value)


@pytest.mark.parametrize(
    "value",
    [
        [],
        None,
        "wrong",
        {"objects": None},
        {"objects": ["wrong"]},
        {"error": True, "msg": "PRIVATE_FIXTURE"},
    ],
)
def test_runner_rejects_unexpected_json(monkeypatch, value):
    obj = client()
    obj.id, obj.csrf_token = 123, "FIXTURE_CSRF"
    monkeypatch.setattr(obj, "post", lambda *a, **kw: SimpleNamespace(json=lambda: value))
    with pytest.raises(FunPayError) as exc:
        obj.runner([])
    assert "PRIVATE_FIXTURE" not in str(exc.value)


def test_initialize_and_refresh_keep_identity_and_csrf(monkeypatch):
    obj = client()
    html = '<div data-app-data=\'{"userId":123,"csrf-token":"FIXTURE_OLD"}\'></div>'
    monkeypatch.setattr(
        obj.session,
        "get",
        Mock(return_value=SimpleNamespace(status_code=200, text=html, headers={})),
    )
    assert obj.initialize() == (123, "", "FIXTURE_OLD")
    newer = '<div data-app-data=\'{"userId":123,"csrf-token":"FIXTURE_NEW"}\'></div>'
    obj.update_csrf_from_html(newer)
    assert obj.csrf_token == "FIXTURE_NEW"
    with pytest.raises(UnauthorizedError):
        obj.update_csrf_from_html(
            '<div data-app-data=\'{"userId":999,"csrf-token":"FIXTURE"}\'></div>'
        )


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), 121])
def test_invalid_timeouts_are_rejected_before_session_creation(timeout):
    with pytest.raises(ValueError):
        FunPayClient("OFFLINE_FIXTURE_NOT_A_REAL_KEY", timeout=timeout)


def test_explicit_cookie_cannot_be_replaced_by_flattening_another_domains_jar():
    obj = client()
    obj.session.cookies.set("golden_key", "FOREIGN_FIXTURE", domain="example.invalid", path="/")
    assert obj._build_cookies()["golden_key"] == "OFFLINE_FIXTURE_NOT_A_REAL_KEY"


def test_get_sales_passes_flat_filters(monkeypatch):
    from funpay_mcp.account import FunPayAccount

    obj = client()
    obj.id, obj.csrf_token = 123, "FIXTURE"
    get = Mock(return_value=SimpleNamespace(text=""))
    monkeypatch.setattr(obj, "get", get)
    assert FunPayAccount(obj).get_sales(False, False, False, limit=2) == []
    assert get.call_args.kwargs["params"] == {
        "exclude_paid": 1,
        "exclude_closed": 1,
        "exclude_refunded": 1,
    }


@pytest.mark.parametrize("value", [0, -1, 1001, True])
def test_sales_limit_is_bounded_before_transport(value):
    from funpay_mcp.account import FunPayAccount

    obj = client()
    with pytest.raises(ValueError):
        FunPayAccount(obj).get_sales(limit=value)


def test_invalid_order_path_never_reaches_transport():
    from funpay_mcp.account import FunPayAccount

    with pytest.raises(ValueError):
        FunPayAccount(client()).get_order("../account/balance")
