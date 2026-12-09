"""Tests for the centralized client capability policy."""

import json

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp_types import ElicitResult, Implementation

from jarvis.interface.client_policy import (
    URL_ELICITATION_INCOMPATIBLE,
    client_identity,
    elicitation_support,
)

INCOMPATIBLE = URL_ELICITATION_INCOMPATIBLE[0].client


def report(ctx: Context) -> dict:
    """Tool that returns what the policy concluded for its caller."""
    support = elicitation_support(ctx)
    identity = client_identity(ctx)
    return {
        "form": support.form,
        "url": support.url,
        "name": identity.name if identity else None,
        "version": identity.version if identity else None,
    }


async def ask_policy(*, can_elicit: bool, name: str | None = None, version: str = "1.0.0") -> dict:
    """Ask the policy about a client with the given identity and capability."""

    async def elicitation_callback(ctx, params):
        return ElicitResult(action="cancel")

    server = MCPServer("test")
    server.add_tool(report)
    client_info = Implementation(name=name, version=version) if name else None
    async with Client(
        server,
        client_info=client_info,
        elicitation_callback=elicitation_callback if can_elicit else None,
    ) as client:
        result = await client.call_tool("report", {})
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_a_declaring_client_may_use_both_modes():
    support = await ask_policy(can_elicit=True, name="some-client")

    assert (support["form"], support["url"]) == (True, True)


@pytest.mark.anyio
async def test_a_client_that_declares_nothing_gets_neither_mode():
    support = await ask_policy(can_elicit=False, name="some-client")

    assert (support["form"], support["url"]) == (False, False)


@pytest.mark.anyio
async def test_chatgpt_work_keeps_forms_but_loses_url_elicitation():
    support = await ask_policy(can_elicit=True, name=INCOMPATIBLE.name, version=INCOMPATIBLE.version)

    assert (support["form"], support["url"]) == (True, False)


@pytest.mark.anyio
async def test_a_new_release_of_that_client_is_assumed_fixed():
    support = await ask_policy(can_elicit=True, name=INCOMPATIBLE.name, version="1.0.1")

    assert support["url"] is True


@pytest.mark.anyio
async def test_classic_chatgpt_is_not_on_the_list():
    support = await ask_policy(can_elicit=True, name="openai-mcp", version="1.0.0")

    assert support["url"] is True


@pytest.mark.anyio
async def test_reads_the_reported_client_identity():
    support = await ask_policy(can_elicit=False, name="some-client", version="2.3.4")

    assert (support["name"], support["version"]) == ("some-client", "2.3.4")
