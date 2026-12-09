"""Which interactive MCP features each client can really use.

A client declares its capabilities on every request, and the MCP spec forbids
sending an elicitation mode the client has not declared. Declaring a mode does
not guarantee the client implements it, though, so this module combines the
declaration with a short list of clients known to fail despite declaring.

Tools ask this module instead of reading capabilities themselves, so every
compatibility exception lives in one place. See docs/client-compatibility.md
for the evidence behind each entry.
"""

from dataclasses import dataclass
from typing import Any

from mcp.server.mcpserver.context import Context


@dataclass(frozen=True)
class ClientIdentity:
    """The name and version a client reports in clientInfo."""

    name: str
    version: str


@dataclass(frozen=True)
class KnownIncompatibility:
    """A client release that declares a capability but rejects its use."""

    client: ClientIdentity
    observed: str


# Clients that declare elicitation.url but reject every URL elicitation.
#
# Matched on exact name and version: a new release is assumed fixed until it
# is tested again with the diagnose_elicitation tool, which keeps a stale entry
# from silently hiding a fix.
URL_ELICITATION_INCOMPATIBLE: tuple[KnownIncompatibility, ...] = (
    KnownIncompatibility(
        client=ClientIdentity(name="openai-mcp (Codex)", version="1.0.0"),
        observed=(
            "ChatGPT Work, 2026-12-07: declares elicitation.form and elicitation.url "
            "on MCP 2026-07-28. Form elicitation completes both MRTR rounds; every "
            "URL elicitation, to the server's own domain or an external one, is "
            "rejected with -32600 'unsupported MCP input request' before it is shown."
        ),
    ),
)


@dataclass(frozen=True)
class ElicitationSupport:
    """Elicitation modes this server may use with the current client."""

    form: bool
    url: bool


def client_identity(ctx: Context) -> ClientIdentity | None:
    """Return the clientInfo of the current request, if the client sent one."""

    # On 2026-07-28 clientInfo travels in each request's _meta; the SDK keeps
    # it on the connection only when the client supplied it.
    try:
        params = ctx.session.client_params
    except Exception:
        return None
    info: Any = params.client_info if params is not None else None
    if info is None:
        return None
    return ClientIdentity(name=info.name, version=info.version)


def _known_url_incompatibility(identity: ClientIdentity | None) -> KnownIncompatibility | None:
    for entry in URL_ELICITATION_INCOMPATIBLE:
        if entry.client == identity:
            return entry
    return None


def elicitation_support(ctx: Context) -> ElicitationSupport:
    """Combine the client's declaration with the known incompatibilities."""

    capabilities = ctx.client_capabilities
    declared = capabilities.elicitation if capabilities else None

    form = declared is not None and declared.form is not None
    url = declared is not None and declared.url is not None

    if url and _known_url_incompatibility(client_identity(ctx)) is not None:
        url = False

    return ElicitationSupport(form=form, url=url)
