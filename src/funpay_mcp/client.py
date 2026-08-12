"""HTTP client for FunPay, modeled after FunPayCardinal's Account class.

This client intentionally avoids the FunPayCardinal code itself and instead
reproduces only the request flow, since the Cardinal package is licensed
under GPL-3.0. The request shapes (paths, payloads, headers, cookies) here
mirror what the live FunPay web app uses; this file does NOT import
FunPayCardinal.
"""
from __future__ import annotations

import re
import time
from typing import Any, Literal

import requests
from bs4 import BeautifulSoup


class FunPayError(Exception):
    """Base exception for FunPay client errors."""


class UnauthorizedError(FunPayError):
    """Golden key is invalid or session has been signed out."""


class RequestFailedError(FunPayError):
    """FunPay returned a non-2xx response where one was expected."""


class RateLimitedError(FunPayError):
    """FunPay returned 429 or an explicit rate-limit message."""


class RefundError(FunPayError):
    """FunPay rejected a refund request."""


FunPayLocale = Literal["ru", "en", "uk"]


class FunPayClient:
    BASE_URL = "https://funpay.com"
    FUNPAY_API_HOSTS = {"funpay.com", "www.funpay.com"}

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
        self.golden_key = golden_key
        self.user_agent = user_agent or (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        )
        self.timeout = timeout
        self.proxy = proxy
        self.locale: FunPayLocale = locale
        self.phpsessid: str | None = None
        self.cookies: dict[str, str] = {}
        self.csrf_token: str | None = None
        self.id: int | None = None
        self.username: str | None = None
        self.last_request_at: float = 0.0
        self._min_interval = 0.4
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
            }
        )
        if proxy:
            self.session.proxies.update(proxy)

    def _is_api_method(self, api_method: str) -> bool:
        if api_method.startswith("http://") or api_method.startswith("https://"):
            host = api_method.split("/")[2] if len(api_method.split("/")) > 2 else ""
            return host in self.FUNPAY_API_HOSTS
        return not api_method.startswith("/")

    def _normalize_url(self, api_method: str) -> str:
        if api_method.startswith("http"):
            return api_method
        if api_method.startswith("/"):
            return f"{self.BASE_URL}{api_method}"
        return f"{self.BASE_URL}/{api_method}"

    def _build_cookies(self, exclude_phpsessid: bool = False) -> dict[str, str]:
        cookies = {"golden_key": self.golden_key}
        if not self._is_api_method("placeholder"):
            cookies["cookie_prefs"] = "1"
        cookies.update(self.cookies)
        if self.phpsessid and not exclude_phpsessid:
            cookies["PHPSESSID"] = self.phpsessid
        return cookies

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self.last_request_at
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self.last_request_at = time.monotonic()

    def _extract_csrf(self, html: str) -> str | None:
        m = re.search(r'data-app-data="([^"]+)"', html)
        if not m:
            return None
        raw = m.group(1).replace("&quot;", '"').replace("&amp;", "&")
        for key in ("csrf-token", "csrfToken", "csrf_token"):
            m2 = re.search(rf'"{key}"\s*:\s*"([^"]+)"', raw)
            if m2:
                return m2.group(1)
        return None

    def _extract_self(self, html: str) -> tuple[int | None, str | None]:
        m = re.search(r'data-app-data="([^"]+)"', html)
        if m:
            raw = m.group(1).replace("&quot;", '"').replace("&amp;", "&")
            uid_m = re.search(r'"userId"\s*:\s*(\d+)', raw)
            if uid_m:
                user_id = int(uid_m.group(1))
            else:
                user_id = None
            soup = BeautifulSoup(html, "lxml")
            username = None
            name_node = soup.find("div", class_="user-link-name")
            if name_node:
                username = name_node.get_text(strip=True) or None
            return user_id, username
        m = re.search(r'<meta name="user-id" content="(\d+)">', html)
        if m:
            return int(m.group(1)), None
        return None, None

    def request(
        self,
        method: Literal["get", "post"],
        api_method: str,
        headers: dict[str, str] | None = None,
        payload: Any = None,
        *,
        exclude_phpsessid: bool = False,
        raise_not_200: bool = False,
    ) -> requests.Response:
        url = self._normalize_url(api_method)
        is_api = self._is_api_method(api_method)
        cookies = {"golden_key": self.golden_key}
        if is_api:
            cookies.update(self.cookies)
        else:
            cookies["cookie_prefs"] = "1"
            cookies.update(self.cookies)
            if self.phpsessid and not exclude_phpsessid:
                cookies["PHPSESSID"] = self.phpsessid

        req_headers = dict(self.session.headers)
        if headers:
            req_headers.update(headers)

        self._throttle()
        if method == "get":
            response = self.session.get(
                url, headers=req_headers, cookies=cookies, params=payload if is_api else None,
                timeout=self.timeout,
            )
        else:
            response = self.session.post(
                url, headers=req_headers, cookies=cookies, data=payload, timeout=self.timeout,
            )

        new_phpsessid = response.cookies.get("PHPSESSID")
        if new_phpsessid:
            self.phpsessid = new_phpsessid

        if response.status_code == 429:
            raise RateLimitedError(f"FunPay returned 429 for {url}")
        if raise_not_200 and response.status_code != 200:
            raise RequestFailedError(
                f"FunPay returned {response.status_code} for {url}: {response.text[:200]}"
            )
        return response

    def get(self, api_method: str, headers: dict[str, str] | None = None, **params: Any) -> requests.Response:
        return self.request("get", api_method, headers=headers, payload=params)

    def post(
        self,
        api_method: str,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> requests.Response:
        return self.request("post", api_method, headers=headers, payload=payload or {})

    def initialize(self) -> None:
        response = self.get("/", raise_not_200=True)
        html = response.text
        csrf = self._extract_csrf(html)
        if not csrf:
            raise UnauthorizedError("Could not find CSRF token; check the golden_key")
        self.csrf_token = csrf
        user_id, username = self._extract_self(html)
        if user_id is None:
            raise UnauthorizedError("Could not detect self user-id; check the golden_key")
        self.id = user_id
        self.username = username
        soup = BeautifulSoup(html, "lxml")
        active_sales_el = soup.find("a", href=re.compile(r"/orders/trade"))
        if active_sales_el:
            counter = active_sales_el.find("span", class_="counter")
            if counter and counter.text.strip().isdigit():
                pass

    def ensure_initialized(self) -> None:
        if not self.csrf_token or not self.id:
            self.initialize()

    def update_csrf_from_html(self, html: str) -> None:
        token = self._extract_csrf(html)
        if token:
            self.csrf_token = token
