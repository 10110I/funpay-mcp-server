"""Bounded, single-origin HTTP transport for the unofficial FunPay web integration."""

from __future__ import annotations

import json
import math
import threading
import time
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup


class FunPayError(Exception):
    """A safe, actionable integration error (never a raw response body)."""


class UnauthorizedError(FunPayError):
    pass


class RequestFailedError(FunPayError):
    pass


class RateLimitedError(FunPayError):
    pass


class RefundError(FunPayError):
    pass


class OperationDeniedError(FunPayError):
    pass


class OperationUncertainError(FunPayError):
    """The write may have happened. Reconcile; do not automatically retry it."""


class OperationConflictError(FunPayError):
    pass


FunPayLocale = Literal["ru", "en", "uk"]


class FunPayClient:
    BASE_URL = "https://funpay.com"
    RUNNER_URL = "runner/"

    def __init__(
        self,
        golden_key: str,
        user_agent: str | None = None,
        timeout: int | float = 15,
        proxy: dict[str, str] | None = None,
        locale: FunPayLocale = "ru",
    ) -> None:
        if not golden_key or not golden_key.strip():
            raise ValueError("golden_key is required")
        if not math.isfinite(timeout) or not 0 < timeout <= 120:
            raise ValueError("timeout must be finite and in (0, 120] seconds")
        if locale not in ("ru", "en", "uk"):
            raise ValueError("unsupported FunPay locale")
        self.golden_key = golden_key
        self.user_agent = user_agent or (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        )
        self.timeout, self.proxy, self.locale = timeout, proxy, locale
        self.session = requests.Session()
        # No ambient proxy, .netrc credentials, or CA overrides from the agent's environment.
        self.session.trust_env = False
        self.session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": f"{locale},en;q=0.8",
            }
        )
        if proxy:
            self.session.proxies.update(proxy)
        self.id: int | None = None
        self.username: str | None = None
        self.csrf_token: str | None = None
        self.last_request_at = 0.0
        self._min_interval = 0.4
        self._lock = threading.RLock()
        self._closed = False

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self.session.close()
                self._closed = True

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self.last_request_at
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self.last_request_at = time.monotonic()

    def _build_cookies(self) -> dict[str, str]:
        # Requests preserves PHPSESSID in its domain-scoped cookie jar itself.
        return {"golden_key": self.golden_key, "cookie_prefs": "1"}

    def _extract_app_data(self, html: str) -> dict[str, Any]:
        soup = BeautifulSoup(html, "lxml")
        node = soup.select_one("[data-app-data]")
        if node is None:
            return {}
        try:
            data = json.loads(str(node["data-app-data"]))
        except (TypeError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        result = {}
        uid = data.get("userId")
        if isinstance(uid, int) and not isinstance(uid, bool):
            result["user_id"] = uid
        for key in ("csrf-token", "csrfToken", "csrf_token"):
            if isinstance(data.get(key), str) and data[key]:
                result["csrf_token"] = data[key]
                break
        return result

    def request(
        self,
        method: Literal["get", "post"],
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        data: Any = None,
        *,
        raise_not_200: bool = False,
    ) -> requests.Response:
        if method not in ("get", "post"):
            raise ValueError("unsupported HTTP method")
        if path.startswith("//") or "\\" in path:
            raise ValueError("only FunPay HTTPS URLs are permitted")
        url = urljoin(self.BASE_URL + "/", path)
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.hostname != "funpay.com"
            or parts.port not in (None, 443)
            or parts.username
            or parts.password
            or parts.fragment
        ):
            raise ValueError("only FunPay HTTPS URLs are permitted")
        with self._lock:
            if self._closed:
                raise RequestFailedError("FunPay client is closed")
            self._throttle()
            kwargs: dict[str, Any] = dict(
                headers=headers,
                cookies=self._build_cookies(),
                params=params,
                timeout=self.timeout,
                allow_redirects=False,
            )
            try:
                if method == "get":
                    response = self.session.get(url, **kwargs)
                else:
                    response = self.session.post(url, data=data, **kwargs)
            except requests.RequestException:
                raise RequestFailedError(
                    "FunPay transport failed; a write may be uncertain"
                ) from None
            if response.status_code == 429:
                raise RateLimitedError("FunPay rate limit reached; no automatic write retry")
            if response.status_code in (401, 403):
                raise UnauthorizedError("FunPay authentication was rejected")
            if 300 <= response.status_code < 400:
                raise RequestFailedError("FunPay redirect refused; credentials were not forwarded")
            if raise_not_200 and response.status_code != 200:
                raise RequestFailedError(f"FunPay returned HTTP {response.status_code}")
            if response.status_code == 200:
                self.update_csrf_from_html(response.text)
            return response

    def get(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        *,
        params: dict[str, Any] | None = None,
        raise_not_200: bool = False,
        **query: Any,
    ) -> requests.Response:
        if params is not None and query:
            raise ValueError("use params or keyword query parameters, not both")
        return self.request(
            "get",
            path,
            headers=headers,
            params=params if params is not None else query,
            raise_not_200=raise_not_200,
        )

    def post(
        self,
        path: str,
        data: Any = None,
        headers: dict[str, str] | None = None,
        *,
        raise_not_200: bool = False,
    ) -> requests.Response:
        return self.request("post", path, headers=headers, data=data, raise_not_200=raise_not_200)

    def initialize(self) -> tuple[int, str, str]:
        with self._lock:
            response = self.get("", raise_not_200=True)
            app = self._extract_app_data(response.text)
            if not app.get("user_id") or not app.get("csrf_token"):
                raise UnauthorizedError("Profile not detected; check the configured session")
            if self.id is not None and self.id != app["user_id"]:
                raise UnauthorizedError(
                    "FunPay account identity changed; restart with the intended account"
                )
            self.id, self.csrf_token = app["user_id"], app["csrf_token"]
            node = BeautifulSoup(response.text, "lxml").select_one(".user-link-name")
            self.username = node.get_text(strip=True) if node else None
            return self.id, self.username or "", self.csrf_token

    def ensure_initialized(self) -> None:
        with self._lock:
            if not self.csrf_token or not self.id:
                self.initialize()

    def runner(self, objects: list[dict[str, Any]], request: Any = None) -> list[dict[str, Any]]:
        self.ensure_initialized()
        headers = {
            "accept": "*/*",
            "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
            "x-requested-with": "XMLHttpRequest",
        }
        payload = {
            "objects": json.dumps(objects),
            "request": "false" if request is None else json.dumps(request),
            "csrf_token": self.csrf_token,
        }
        response = self.post(self.RUNNER_URL, data=payload, headers=headers, raise_not_200=True)
        try:
            data = response.json()
        except ValueError:
            raise RequestFailedError("runner/ returned invalid JSON") from None
        if not isinstance(data, dict):
            raise RequestFailedError("runner/ returned an unexpected envelope")
        if data.get("error"):
            raise FunPayError("runner/ rejected the request")
        result = data.get("objects")
        if not isinstance(result, list) or not all(isinstance(obj, dict) for obj in result):
            raise RequestFailedError("runner/ returned an invalid objects list")
        return result

    def update_csrf_from_html(self, html: str) -> None:
        app = self._extract_app_data(html)
        if self.id is not None and app.get("user_id") not in (None, self.id):
            raise UnauthorizedError("FunPay session identity changed or expired")
        if app.get("csrf_token"):
            self.csrf_token = app["csrf_token"]
