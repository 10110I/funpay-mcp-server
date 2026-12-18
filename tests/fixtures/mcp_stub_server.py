"""Explicitly synthetic backend for exercising the real stdio MCP protocol offline."""

import socket

from funpay_mcp import server
from funpay_mcp.models import Balance, OrderShortcut


def deny(*args, **kwargs):
    raise AssertionError("Offline MCP fixture must never access a network")


socket.socket.connect = deny


class OfflineFixtureBackend:
    def get_balance(self):
        return Balance(
            total_rub=17,
            available_rub=17,
            total_usd=0,
            available_usd=0,
            total_eur=0,
            available_eur=0,
        )

    def get_sales(self, include_paid=True, include_closed=True, include_refunded=True, limit=100):
        assert include_paid is False and limit == 2
        return [
            OrderShortcut(
                id="OFFLINEFIXTURE1",
                description="SYNTHETIC MCP FIXTURE",
                price=10,
                buyer_username="FIXTURE_BUYER",
                buyer_id=456,
                chat_id=42,
                status="unknown",
            )
        ]

    def send_message(self, *args, **kwargs):
        raise RuntimeError("PRIVATE_FIXTURE_MUST_NOT_APPEAR_IN_TOOL_ERROR")


server._build_account = lambda: OfflineFixtureBackend()
server.main()
