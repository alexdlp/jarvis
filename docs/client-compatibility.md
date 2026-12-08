# MCP client compatibility

Jarvis decides which interactive MCP features to use per request, from what
the client declares and from a short list of known exceptions in
`src/jarvis/interface/client_policy.py`. This document records the evidence
behind those exceptions and how to check them again.

## Elicitation results (2026-12-07)

All clients negotiated MCP `2026-07-28`, where elicitation is delivered through
multi-round-trip requests (MRTR): the tool returns an `InputRequiredResult` and
the client retries the call with `inputResponses`.

| Client (`clientInfo`) | Surface | Declared `elicitation` | Form | URL |
| --- | --- | --- | --- | --- |
| `openai-mcp` 1.0.0 | ChatGPT (classic) | none | Rejected | Rejected |
| `openai-mcp (Codex)` 1.0.0 | ChatGPT Work | `form`, `url` | Works, both rounds | Rejected |
| `Anthropic/ClaudeAI` 1.0.0 | Claude Desktop | none | Auto-cancelled | Auto-cancelled |

ChatGPT (classic) follows the spec: it declares nothing and rejects every
elicitation with `MCP input requires an elicitation-capable caller`. Jarvis
never sends it one; `connect_google_calendar` returns the authorization link
as a normal result instead.

Claude Desktop also declares nothing (only the `io.modelcontextprotocol/ui`
extension). It never shows the elicitation: about half a second later it
retries the call with `inputResponses: {"diagnostic": {"action": "cancel"}}`,
in all three modes. MRTR itself works; elicitation is simply not offered to
the user. Jarvis sends it the link as a normal result, like ChatGPT (classic).

ChatGPT Work declares URL elicitation but rejects it. This is the only entry in
`URL_ELICITATION_INCOMPATIBLE`.

### ChatGPT Work: what was tested

The `diagnose_elicitation` tool sent one elicitation per mode, with no OAuth,
storage or business logic involved. The client also advertised
`extensions["openai/elicitation"] = {"userVerification": {}}`, Codex's
experimental device-verification mode, unrelated to OAuth.

| Mode | Request sent (`inputRequests.diagnostic.params`) | Result |
| --- | --- | --- |
| `form_standard` | `mode: "form"`, one string field | Form shown; retry arrived with `action: "accept"` and the typed word |
| `url_same_origin` | `mode: "url"`, a page on the Jarvis API domain | `-32600: unsupported MCP input request`; no retry |
| `url_external` | `mode: "url"`, `https://example.com/` | `-32600: unsupported MCP input request`; no retry |

The URL requests match the URL-mode example in the
[MCP elicitation spec](https://modelcontextprotocol.io/specification/draft/client/elicitation).
The form request uses the same mechanism and succeeds, so the failure is
specific to URL mode in this client and independent of the URL's domain.
`connect_google_calendar` failed the same way before the exception was added.

## How the exception works

`elicitation_support(ctx)` returns which modes a tool may use:

- A mode is allowed only if the client declares it.
- URL mode is also withheld from clients listed in `URL_ELICITATION_INCOMPATIBLE`,
  matched on exact `clientInfo.name` and `clientInfo.version`.

Form elicitation stays available to ChatGPT Work. Clients that declare URL
elicitation and are not listed keep using it.

Matching the exact version is deliberate: a new client release is treated as
fixed until tested. If a new release still fails, `connect_google_calendar`
will fail in that client again, and the entry needs its version updated.

## Repeating the checks

1. On a branch, add `diagnose_elicitation` to `TOOLS` in
   `src/jarvis/interface/tools/__init__.py` and deploy with `make apply`.
2. Refresh the connector's tools in the client.
3. In separate chats, ask the client to run `diagnose_elicitation` with each
   mode: `form_standard`, `url_same_origin`, `url_external`.
4. Read the results with `make logs MINUTES=15`. Each call logs `client_info`,
   `client_capabilities` and the serialized `InputRequiredResult` (URLs reduced
   to scheme, host and path). A `round=2 input_responses=` line means the
   client resumed the call; its absence means it never presented the request.
5. Update the table above and `URL_ELICITATION_INCOMPATIBLE`, then remove the
   tool from `TOOLS` again.
