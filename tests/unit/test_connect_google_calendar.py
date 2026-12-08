"""Tests for the connect_google_calendar tool's elicitation flow."""

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp_types import ElicitResult

from jarvis.interface.tools import google_calendar

AUTHORIZATION_URL = "https://accounts.google.com/o/oauth2/auth?state=test"


class FakeGoogle:
    """Stand in for DynamoDB and Google, recording what the tool did."""

    def __init__(self, connected: bool = False) -> None:
        self.connected = connected
        self.saved_requests: list[dict] = []

    def has_google_credentials(self, user_id: str) -> bool:
        return self.connected

    def build_google_authorization(self, state: str) -> tuple[str, str]:
        return AUTHORIZATION_URL, "verifier"

    def save_google_oauth_request(self, **kwargs) -> None:
        self.saved_requests.append(kwargs)


@pytest.fixture
def google(monkeypatch) -> FakeGoogle:
    """Replace every external dependency the tool touches."""
    fake = FakeGoogle()
    monkeypatch.setenv("JARVIS_WORKSPACE", "test")
    monkeypatch.setattr(google_calendar, "get_authenticated_user_id", lambda ctx: "user-1")
    monkeypatch.setattr(google_calendar, "has_google_credentials", fake.has_google_credentials)
    monkeypatch.setattr(google_calendar, "build_google_authorization", fake.build_google_authorization)
    monkeypatch.setattr(google_calendar, "save_google_oauth_request", fake.save_google_oauth_request)
    return fake


async def call_tool(user_action: str | None, on_elicit=None):
    """Call the tool through a real MCP client; it drives both rounds."""
    elicitations = []

    async def elicitation_callback(ctx, params):
        elicitations.append(params)
        if on_elicit:
            on_elicit()
        return ElicitResult(action=user_action)

    server = MCPServer("test")
    server.add_tool(google_calendar.connect_google_calendar)
    async with Client(server, elicitation_callback=elicitation_callback) as client:
        result = await client.call_tool("connect_google_calendar", {})
    return result, elicitations


@pytest.mark.anyio
async def test_asks_the_client_to_open_the_google_url(google):
    """Round 1 sends a URL elicitation and stores the pending request."""
    _, elicitations = await call_tool("decline")

    assert len(elicitations) == 1
    assert elicitations[0].mode == "url"
    assert elicitations[0].url == AUTHORIZATION_URL
    assert google.saved_requests[0]["user_id"] == "user-1"
    assert google.saved_requests[0]["state"].startswith("test.")


@pytest.mark.anyio
async def test_reports_connected_when_the_callback_completed(google):
    """Accepted and the credentials exist by round 2."""
    def user_finishes_in_google():
        google.connected = True

    result, _ = await call_tool("accept", on_elicit=user_finishes_in_google)

    assert result.structured_content["status"] == "connected"


@pytest.mark.anyio
async def test_reports_pending_when_the_callback_has_not_arrived(google):
    """'accept' alone does not mean connected; DynamoDB decides."""
    result, _ = await call_tool("accept")

    assert result.structured_content["status"] == "pending"


@pytest.mark.anyio
@pytest.mark.parametrize("action", ["decline", "cancel"])
async def test_reports_declined_when_the_user_does_not_accept(google, action):
    result, _ = await call_tool(action)

    assert result.structured_content["status"] == "declined"


@pytest.mark.anyio
async def test_does_not_ask_again_when_already_connected(google):
    """An existing connection short-circuits before any elicitation."""
    google.connected = True

    result, elicitations = await call_tool("accept")

    assert result.structured_content["status"] == "connected"
    assert elicitations == []
    assert google.saved_requests == []


@pytest.mark.anyio
async def test_returns_the_link_when_the_client_cannot_elicit(google):
    """A client without elicitation support, like ChatGPT, gets the URL as a result."""
    server = MCPServer("test")
    server.add_tool(google_calendar.connect_google_calendar)

    # No elicitation_callback: the client declares no elicitation capability.
    async with Client(server) as client:
        result = await client.call_tool("connect_google_calendar", {})

    assert result.structured_content["status"] == "authorization_required"
    assert result.structured_content["authorization_url"] == AUTHORIZATION_URL
    assert google.saved_requests[0]["user_id"] == "user-1"


@pytest.mark.anyio
async def test_chatgpt_work_gets_the_link_instead_of_a_url_elicitation(google):
    """ChatGPT Work declares URL elicitation but rejects it; the policy routes it to the link."""
    from mcp_types import Implementation

    from jarvis.interface.client_policy import URL_ELICITATION_INCOMPATIBLE

    work = URL_ELICITATION_INCOMPATIBLE[0].client
    elicitations = []

    async def elicitation_callback(ctx, params):
        elicitations.append(params)
        return ElicitResult(action="accept")

    server = MCPServer("test")
    server.add_tool(google_calendar.connect_google_calendar)
    async with Client(
        server,
        client_info=Implementation(name=work.name, version=work.version),
        elicitation_callback=elicitation_callback,
    ) as client:
        result = await client.call_tool("connect_google_calendar", {})

    assert elicitations == []
    assert result.structured_content["status"] == "authorization_required"
    assert result.structured_content["authorization_url"] == AUTHORIZATION_URL
