"""Tests for the elicitation diagnostic tool."""

import logging

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp_types import ElicitResult

from jarvis.interface.tools.diagnostics import (
    DIAGNOSTIC_SCHEMA,
    EXTERNAL_URL,
    SAME_ORIGIN_PATH,
    _redact,
    diagnose_elicitation,
)


async def run(mode: str, answer: ElicitResult):
    """Call the tool through a real MCP client that answers every elicitation."""
    seen = []

    async def elicitation_callback(ctx, params):
        seen.append(params)
        return answer

    server = MCPServer("test")
    server.add_tool(diagnose_elicitation)
    async with Client(server, elicitation_callback=elicitation_callback) as client:
        result = await client.call_tool("diagnose_elicitation", {"mode": mode})
    return result, seen


@pytest.mark.anyio
async def test_form_standard_round_trip_returns_what_the_user_typed():
    result, seen = await run("form_standard", ElicitResult(action="accept", content={"word": "hola"}))

    assert seen[0].mode == "form"
    assert seen[0].requested_schema == DIAGNOSTIC_SCHEMA
    assert result.structured_content == {
        "mode": "form_standard",
        "round": 2,
        "action": "accept",
        "content": {"word": "hola"},
    }


@pytest.mark.anyio
async def test_url_same_origin_points_at_this_server():
    result, seen = await run("url_same_origin", ElicitResult(action="accept"))

    assert seen[0].mode == "url"
    assert seen[0].url.endswith(f"/{SAME_ORIGIN_PATH}")
    assert result.structured_content["action"] == "accept"


@pytest.mark.anyio
async def test_url_external_points_at_an_unrelated_domain():
    result, seen = await run("url_external", ElicitResult(action="decline"))

    assert seen[0].mode == "url"
    assert seen[0].url == EXTERNAL_URL
    assert result.structured_content["action"] == "decline"


@pytest.mark.anyio
async def test_logs_both_rounds_with_the_serialized_request(caplog):
    caplog.set_level(logging.INFO, logger="jarvis")

    await run("url_external", ElicitResult(action="accept"))

    messages = [record.getMessage() for record in caplog.records]
    assert any("round=1 input_required=" in m and '"resultType": "input_required"' in m for m in messages)
    assert any("round=2 input_responses=" in m and '"action": "accept"' in m for m in messages)
    assert any("client_capabilities=" in m for m in messages)
    assert any("client_info=" in m for m in messages)


def test_redaction_drops_query_and_fragment():
    wire = {"inputRequests": {"k": {"params": {"url": "https://a.example/p?state=secret#x", "message": "m"}}}}

    assert _redact(wire) == {"inputRequests": {"k": {"params": {"url": "https://a.example/p", "message": "m"}}}}
