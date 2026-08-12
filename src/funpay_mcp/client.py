"""HTTP client for FunPay, modeled after FunPayCardinal's Account class.

This client intentionally avoids the FunPayCardinal code itself and instead
reproduces only the request flow, since the Cardinal package is licensed
under GPL-3.0. The request shapes (paths, payloads, headers, cookies) here
mirror what the live FunPay web app uses; this file does NOT import
FunPayCardinal.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Literal

import requests
from bs4 import BeautifulSoup


class FunPayError(Exception):
    pass


class UnauthorizedError(FunPayError):
    pass


class RequestFailedError(FunPayError):
    pass


class RateLimitedError(FunPayError):
    pass


class RefundError(FunPayError):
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
        self.golden_key = golden_key
        self.user_agent = user_agent or (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        )
        self.timeout = timeout
        self.proxy = proxy
        self.locale: FunPayLocale = locale
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
        })
        if proxy:
            self.session.proxies.update(proxy)
        self.id: int | None = None
        self.username: str | None = None
        self.csrf_token: str | None = None
        self.last_request_at: float = 0.0
        self._min_interval = 0.4

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self.last_request_at
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self.last_request_at = time.monotonic()

    def _build_cookies(self) -> dict[str, str]:
        cookies = {"golden_key": self.golden_key, "cookie_prefs": "1"}
        for c in self.session.cookies:
            cookies[c.name] = c.value
        return cookies

    def _extract_app_data(self, html: str) -> dict[str, Any]:
        m = re.search(r'data-app-data="([^"]+)"', html)
        if not m:
            return {}
        raw = m.group(1).replace("&quot;", '"').replace("&amp;", "&")
        out: dict[str, Any] = {}
        uid = re.search(r'"userId"\s*:\s*(\d+)', raw)
        if uid:
            out["user_id"] = int(uid.group(1))
        for key in ("csrf-token", "csrfToken", "csrf_token"):
            t = re.search(rf'"{key}"\s*:\s*"([^"]+)"', raw)
            if t:
                out["csrf_token"] = t.group(1)
                break
        return out

    def _extract_self_from_html(self, html: str) -> tuple[int | None, str | None]:
        app = self._extract_app_data(html)
        if app.get("user_id") is not None:
            soup = BeautifulSoup(html, "lxml")
            username = None
            node = soup.find("div", class_="user-link-name")
            if node:
                username = node.get_text(strip=True) or None
            return app["user_id"], username
        m = re.search(r'<meta name="user-id" content="(\d+)">', html)
        if m:
            return int(m.group(1)), None
        return None, None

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
        if path.startswith("http"):
            url = path
        elif path.startswith("/"):
            url = f"{self.BASE_URL}{path}"
        else:
            url = f"{self.BASE_URL}/{path}"
        cookies = self._build_cookies()
        req_headers = dict(self.session.headers)
        if headers:
            req_headers.update(headers)
        self._throttle()
        if method == "get":
            response = self.session.get(url, headers=req_headers, cookies=cookies, params=params, timeout=self.timeout)
        else:
            response = self.session.post(url, headers=req_headers, cookies=cookies, params=params, data=data, timeout=self.timeout)
        if response.status_code == 429:
            raise RateLimitedError(f"FunPay returned 429 for {url}")
        if raise_not_200 and response.status_code != 200:
            raise RequestFailedError(
                f"FunPay returned {response.status_code} for {url}: {response.text[:200]}"
            )
        return response

    def get(self, path: str, headers: dict[str, str] | None = None, *, raise_not_200: bool = False, **params: Any) -> requests.Response:
        return self.request("get", path, headers=headers, params=params, raise_not_200=raise_not_200)

    def post(self, path: str, data: Any = None, headers: dict[str, str] | None = None, *, raise_not_200: bool = False) -> requests.Response:
        return self.request("post", path, headers=headers, data=data, raise_not_200=raise_not_200)

    def initialize(self) -> tuple[int, str, str]:
        response = self.get("", raise_not_200=True)
        app = self._extract_app_data(response.text)
        if not app.get("user_id") or not app.get("csrf_token"):
            raise UnauthorizedError("Profile not detected; check the golden_key")
        self.id = app["user_id"]
        self.csrf_token = app["csrf_token"]
        soup = BeautifulSoup(response.text, "lxml")
        name_node = soup.find("div", class_="user-link-name")
        self.username = name_node.get_text(strip=True) if name_node else None
        return self.id, self.username or "", self.csrf_token

    def ensure_initialized(self) -> None:
        if not self.csrf_token or not self.id:
            self.initialize()

    def runner(
        self,
        objects: list[dict[str, Any]],
        request: Any = None,
    ) -> list[dict[str, Any]]:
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
        except ValueError as exc:
            raise RequestFailedError(f"runner/ did not return JSON: {response.text[:200]}") from exc
        if isinstance(data, dict) and data.get("error"):
            raise UnauthorizedError(data.get("msg") or "runner/ error")
        return data.get("objects", [])

    def update_csrf_from_html(self, html: str) -> None:
        app = self._extract_app_data(html)
        if app.get("csrf_token"):
            self.csrf_token = app["csrf_token"]
