import os
import secrets

from typing import Literal
from pydantic import BaseModel

from mcp.server.mcpserver.context import Context

from jarvis.logger import logger
from jarvis.integrations.google_oauth import build_google_authorization
from jarvis.interface.client_policy import client_identity, elicitation_support
from jarvis.interface.identity import get_authenticated_user_id
from jarvis.storage.google_oauth import save_google_oauth_request, has_google_credentials
from mcp.types import ElicitRequest, ElicitRequestURLParams, ElicitResult, InputRequiredResult

ELICITATION_KEY = "google_auth"

class GoogleConnectionResult(BaseModel):
    """Outcome of a Google Calendar connection attempt."""

    status: Literal["connected", "pending", "declined", "authorization_required"]
    message: str
    authorization_url: str | None = None

def connect_google_calendar(ctx: Context) -> GoogleConnectionResult | InputRequiredResult:
    """Connect the authenticated user's Google Calendar

    If the result is authorization_required, show the authorization_url to the
    user and call this tool again once they have authorized.

    If the result says the connection is pending or was declined, ask the user
    whether they want to try again, and call this tool again if they do.
    """

    # Identify the caller using the Cognito token validated by API Gateway.
    user_id = get_authenticated_user_id(ctx)
    logger.info(f"connect_google_calendar called protocol={ctx.protocol_version}")

    # Record who the client is, what it declares, and what the policy allows.
    support = elicitation_support(ctx)
    logger.info(f"connect_google_calendar client={client_identity(ctx)}")
    logger.info(f"connect_google_calendar client capabilities={ctx.client_capabilities}")
    logger.info(f"connect_google_calendar elicitation support={support}")

    # ROUND 2: Check if the user has already authorized Google Calendar access
    answer = (ctx.input_responses or {}).get(ELICITATION_KEY)
    
    if answer is not None:
        # Guard the attribute: a misbehaving client could send another response type.
        action = answer.action if isinstance(answer, ElicitResult) else type(answer).__name__
        logger.info(f"connect_google_calendar round 2 action={action}")

        # The user has already responded to the authorization request. Check if they accepted or declined.
        if not isinstance(answer, ElicitResult) or answer.action != "accept":
            logger.info("connect_google_calendar result status=declined")
            return GoogleConnectionResult(status="declined", 
                                          message="User did not authorize Google Calendar access.")

        # "accept" action only means the user clicked the link. Truth lives in DynamoDB
        if has_google_credentials(user_id):
            logger.info("connect_google_calendar result status=connected")
            return GoogleConnectionResult(status="connected", 
                                          message="Google Calendar is connected.")
        
        # The user clicked the link but has not completed the authorization yet.
        logger.info("connect_google_calendar result status=pending")
        return GoogleConnectionResult(status="pending", 
                                      message="The connection has not been completed yet.")

    # Already connected. Don't ask for authorization again.
    if has_google_credentials(user_id):
        logger.info("connect_google_calendar already connected")
        return GoogleConnectionResult(status="connected", 
                                      message="Google Calendar is already connected.")

    # ROUND 1: Ask the user to open the authorization link in their browser
    # Read the originating deployment's identifier, provided by Terraform.
    workspace = os.environ["JARVIS_WORKSPACE"]

    # Identify this attempt and preserve its originating deployment.
    state = f"{workspace}.{secrets.token_urlsafe(32)}"

    # Build the Google authorization link and generate its private verifier.
    authorization_url, code_verifier = build_google_authorization(state)

    # Store the pending request before allowing the user to begin authorizing.
    save_google_oauth_request(
        user_id=user_id,
        state=state,
        code_verifier=code_verifier,
    )

    # Clients that cannot show a URL elicitation get the link as a normal result.
    # The client policy decides, including known clients that declare it but fail.
    if not support.url:
        logger.info("connect_google_calendar round 1: client cannot elicit, returning link")
        return GoogleConnectionResult(
            status="authorization_required",
            message=(
                "Google Calendar is not connected yet. Give the user authorization_url as a "
                "single markdown link titled 'Connect Google Calendar'; never print the raw URL. "
                "Ask them to tell you when they have finished, then call this tool again."
            ),
            authorization_url=authorization_url,
        )

    # Ask the client to show the authorization link; the verifier stays on the server.
    logger.info("connect_google_calendar round 1: URL elicitation requested")
    return InputRequiredResult(
        input_requests = {
            ELICITATION_KEY: ElicitRequest(
                params = ElicitRequestURLParams(
                    message = "Authorize Jarvis to access your Google Calendar.",
                    url = authorization_url,
                )
            )
        }
    )
    
