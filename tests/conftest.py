"""All normal tests are offline; live checks are an explicit separate script."""

import socket

import pytest
import requests


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("Network access is forbidden in offline tests")

    monkeypatch.setattr(requests.sessions.Session, "request", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    for name in ("FUNPAY_GOLDEN_KEY", "FUNPAY_ALLOWED_MUTATIONS", "FUNPAY_READ_ONLY"):
        monkeypatch.delenv(name, raising=False)
