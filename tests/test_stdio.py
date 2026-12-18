"""Real MCP handshake/list/call over a subprocess stdio transport, without credentials."""

import asyncio
import json
import os
import sys

from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def probe(tmp_path, *, stub=False, writes=False, invalid_calls=False):
    args = (
        ["-I", str(Path(__file__).parent / "fixtures" / "mcp_stub_server.py")]
        if stub
        else ["-I", "-m", "funpay_mcp"]
    )
    env = {
        "PATH": os.defpath,
        "HOME": str(tmp_path),
        "FUNPAY_READ_ONLY": "false" if writes else "true",
        "FUNPAY_STATE_DIR": str(tmp_path / "state"),
        "FUNPAY_ALLOWED_MUTATIONS": "send_message" if writes else "",
    }
    params = StdioServerParameters(command=sys.executable, args=args, env=env)

    async def run_session():
        async with stdio_client(params) as (read, write):
            async with ClientSession(
                read, write, read_timeout_seconds=timedelta(seconds=10)
            ) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                if invalid_calls:
                    return [
                        await session.call_tool(name, arguments)
                        for name, arguments in (
                            ("send_message", {"chat_id": 42, "text": "PRIVATE_FIXTURE_INPUT"}),
                            (
                                "send_message",
                                {
                                    "chat_id": [],
                                    "text": "PRIVATE_FIXTURE_INPUT",
                                    "request_id": "req1",
                                },
                            ),
                            (
                                "send_message",
                                {
                                    "chat_id": 42,
                                    "text": {"nested": "PRIVATE_FIXTURE_INPUT"},
                                    "request_id": "req1",
                                },
                            ),
                            ("get_order", {"order_id": ["PRIVATE_FIXTURE_INPUT"]}),
                        )
                    ]
                balance = await session.call_tool("get_balance", {})
                sales = await session.call_tool("get_sales", {"include_paid": False, "limit": 2})
                forbidden = await session.call_tool(
                    "refund",
                    {
                        "order_id": "OFFLINEFIXTURE1",
                        "request_id": "req1",
                        "confirmation": "refund:OFFLINEFIXTURE1",
                    },
                )
                mutation = None
                if writes:
                    mutation = await session.call_tool(
                        "send_message",
                        {"chat_id": 42, "text": "PRIVATE_FIXTURE_INPUT", "request_id": "req1"},
                    )
                return tools, balance, sales, forbidden, mutation

    return await asyncio.wait_for(run_session(), timeout=20)


def text(result):
    return " ".join(item.text for item in result.content if hasattr(item, "text"))


def test_real_stdio_works_without_credentials_and_exposes_only_read_tools(tmp_path):
    tools, balance, sales, forbidden, _ = asyncio.run(probe(tmp_path))
    assert len(tools) == 14
    assert all(tool.annotations.readOnlyHint for tool in tools)
    assert {"get_chats_histories", "get_orders_counters", "get_operation_status"} <= {
        t.name for t in tools
    }
    assert balance.isError and sales.isError and forbidden.isError
    assert "positional argument" not in text(balance) + text(sales)
    assert not (tmp_path / "state").exists()


def test_real_stdio_balance_and_sales_use_correct_backend_signatures(tmp_path):
    _, balance, sales, forbidden, _ = asyncio.run(probe(tmp_path, stub=True))
    assert not balance.isError and not sales.isError and forbidden.isError
    assert json.loads(text(balance))["available_rub"] == 17
    assert "OFFLINEFIXTURE1" in text(sales)
    assert not (tmp_path / "state").exists()


def test_only_allowlisted_write_is_discovered_and_private_errors_are_sanitized(tmp_path):
    tools, _, _, forbidden, mutation = asyncio.run(probe(tmp_path, stub=True, writes=True))
    names = {t.name for t in tools}
    assert len(names) == 15 and "send_message" in names and "refund" not in names
    assert forbidden.isError and mutation.isError
    assert "PRIVATE_FIXTURE" not in text(mutation)


def test_real_stdio_schema_errors_never_echo_private_inputs(tmp_path):
    results = asyncio.run(probe(tmp_path, stub=True, writes=True, invalid_calls=True))
    for result in results:
        assert result.isError
        assert "PRIVATE_FIXTURE" not in result.model_dump_json()
        assert "input_value" not in text(result)
