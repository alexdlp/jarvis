"""Diagnostic tool to find out which elicitation a client really supports.

Each mode sends one multi-round-trip elicitation with no OAuth, storage or
business logic involved, so a failure can only come from the client:

- form_standard: a standard MCP form asking for one word.
- url_same_origin: a URL elicitation pointing at this server's own domain.
- url_external: a URL elicitation pointing at an unrelated external domain.

Every call logs the client identity, protocol version, declared capabilities,
the serialized InputRequiredResult (URLs reduced to scheme, host and path) and,
on a retry, the input_responses received. A round 1 with no later round 2
means the client failed to present the elicitation; a round 2 means MRTR
resumed and the client delivered the user's answer.

Not registered in production. To repeat the checks (for example after an
OpenAI client update), add it to jarvis.interface.tools.TOOLS on a branch,
deploy, run each mode, and compare with docs/client-compatibility.md.
"""

import json
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

from mcp.server.mcpserver.context import Context
from mcp.types import (
    ElicitRequest,
    ElicitRequestFormParams,
    ElicitRequestURLParams,
    ElicitResult,
    InputRequiredResult,
)

from jarvis.interface.client_policy import client_identity
from jarvis.logger import logger

DIAGNOSTIC_KEY = "diagnostic"

EXTERNAL_URL = "https://example.com/"

# Public, harmless page served by this same deployment.
SAME_ORIGIN_PATH = ".well-known/oauth-protected-resource/mcp"

DIAGNOSTIC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "word": {"type": "string", "title": "Type any word"},
    },
    "required": ["word"],
}

DiagnosticMode = Literal["form_standard", "url_same_origin", "url_external"]


def _redact_url(url: str) -> str:
    """Keep scheme, host and path; drop query and fragment."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _redact(value: Any) -> Any:
    """Redact every "url" field in a serialized structure."""
    if isinstance(value, dict):
        return {
            key: _redact_url(item) if key == "url" and isinstance(item, str) else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _same_origin_url(ctx: Context) -> str:
    """Build a URL on the domain the client used to reach this server."""
    request = ctx.request_context.request
    base = str(request.base_url) if request is not None else "http://localhost/"
    return f"{base.rstrip('/')}/{SAME_ORIGIN_PATH}"


def _build_request(ctx: Context, mode: DiagnosticMode) -> ElicitRequest:
    if mode == "form_standard":
        params = ElicitRequestFormParams(
            message="Jarvis elicitation test: type any word.",
            requested_schema=DIAGNOSTIC_SCHEMA,
        )
    elif mode == "url_same_origin":
        params = ElicitRequestURLParams(
            message="Jarvis elicitation test: open a page on Jarvis's own domain.",
            url=_same_origin_url(ctx),
        )
    else:
        params = ElicitRequestURLParams(
            message="Jarvis elicitation test: open an external page.",
            url=EXTERNAL_URL,
        )
    return ElicitRequest(params=params)


def diagnose_elicitation(ctx: Context, mode: DiagnosticMode) -> dict[str, Any] | InputRequiredResult:
    """Diagnostic: send one elicitation of the given mode and report what came back.

    Only call this tool when the user explicitly asks to test elicitation,
    using the mode they name.
    """

    capabilities = ctx.client_capabilities
    logger.info(f"diagnose_elicitation mode={mode} protocol={ctx.protocol_version}")
    logger.info(f"diagnose_elicitation mode={mode} client_info={client_identity(ctx)}")
    logger.info(f"diagnose_elicitation mode={mode} client_capabilities={capabilities}")

    # ROUND 2: MRTR resumed; report exactly what the client delivered.
    responses = ctx.input_responses
    if responses is not None:
        serialized = {
            key: value.model_dump(by_alias=True, exclude_none=True, mode="json")
            for key, value in responses.items()
        }
        logger.info(f"diagnose_elicitation mode={mode} round=2 input_responses={json.dumps(serialized)}")

        answer = responses.get(DIAGNOSTIC_KEY)
        if isinstance(answer, ElicitResult):
            return {"mode": mode, "round": 2, "action": answer.action, "content": answer.content}
        return {"mode": mode, "round": 2, "unexpected_responses": serialized}

    # ROUND 1: always send the request, even if nothing is declared; the
    # client's reaction is what this tool measures.
    result = InputRequiredResult(input_requests={DIAGNOSTIC_KEY: _build_request(ctx, mode)})
    wire = _redact(result.model_dump(by_alias=True, exclude_none=True, mode="json"))
    logger.info(f"diagnose_elicitation mode={mode} round=1 input_required={json.dumps(wire)}")
    return result
