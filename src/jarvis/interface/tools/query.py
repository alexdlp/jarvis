from __future__ import annotations

import unicodedata
from typing import Annotated, Any

from mcp.server.mcpserver.context import Context
from pydantic import Field

from jarvis.domain import Kind, Status, WorkItem
from jarvis.interface.identity import get_authenticated_user_id
from jarvis.storage.work_items import WorkItemRepository

# Every result is sent back to the model and stays in its context. Past a
# couple of dozen candidates the user cannot pick one anyway, so the model is
# better served by `total` telling it to narrow the search.
MAX_RESULTS = 20


def normalize(text: str) -> str:
    """Return text folded for comparison: no case, no accents, no outer spaces.

    Users type without accents and in any case, so "reunion" has to find
    "Reunión". NFKD splits each accented letter into the base letter plus a
    combining mark, and dropping the marks leaves the base letter.
    """
    decomposed = unicodedata.normalize("NFKD", text.casefold().strip())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def matches(item: WorkItem, text: str) -> bool:
    """Return whether the folded text appears in the item's title or description."""
    needle = normalize(text)
    haystack = normalize(f"{item.title}\n{item.description or ''}")
    return needle in haystack


def summarize(item: WorkItem) -> dict[str, Any]:
    """Return the fields the model needs to tell one candidate from another.

    The description is left out on purpose: it can be long, and the model needs
    it to pick an item, not to read it. Tags stay because they are short and
    update_workitem replaces the whole list: adding one needs the current ones.
    """
    return item.model_dump(
        mode="json",
        include={"id", "title", "kind", "status", "deadline", "parent_id", "tags"},
    )


def query_workitems(
    ctx: Context,
    text: Annotated[
        str | None,
        Field(
            description=(
                "Words the user used to refer to the item, such as 'the budget "
                "one'. Matched against title and description, ignoring case and "
                "accents. Leave empty to list without searching."
            )
        ),
    ] = None,
    kind: Kind | None = None,
    statuses: Annotated[
        list[Status] | None,
        Field(
            description=(
                "Only items in these statuses. When the user asks what is "
                "pending or still to do, pass inbox, active and parked. Leave "
                "empty to include finished and cancelled work too."
            )
        ),
    ] = None,
) -> dict[str, Any]:
    """Find the user's work items by text, kind or status.

    Use it to answer what the user has pending, and before changing an item the
    user names by its words rather than its id: the id needed to change it
    comes from here.

    Never invent or guess an id. Ids come only from this tool or from
    capture_workitem.

    When several items match and it is not clear which one the user means, ask
    them, listing the candidates; do not pick one at random. When none matches,
    say so instead of assuming the item exists.

    `total` counts every match; only the first results are returned. If total is
    larger than the items returned, narrow the search rather than guessing.
    """
    user_id = get_authenticated_user_id(ctx)

    # list_for_user reads an empty set as "accept no status". A model sending
    # [] almost always means "no filter", so it is treated as None here.
    found = WorkItemRepository().list_for_user(
        user_id, kind=kind, statuses=set(statuses) if statuses else None
    )

    # DynamoDB cannot search text, so it is done here over the user's own
    # partition. Fine while one user's items number in the hundreds.
    if text and text.strip():
        found = [item for item in found if matches(item, text)]

    return {
        "items": [summarize(item) for item in found[:MAX_RESULTS]],
        "total": len(found),
    }
