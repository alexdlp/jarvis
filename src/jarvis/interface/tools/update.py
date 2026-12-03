from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field, ValidationError

from jarvis.domain import Importance, Kind, Status, apply_changes
from jarvis.interface.identity import get_authenticated_user_id
from jarvis.logger import logger
from jarvis.storage.dynamodb import WorkItemChanged, WorkItemNotFound
from jarvis.storage.work_items import WorkItemRepository


class WorkItemChanges(BaseModel):
    """The fields to change. Send only those; any field left out keeps its value.

    Send null to clear a field that can be empty: deadline, description,
    estimate_minutes, parent_id.
    """

    # Every field defaults to None so it can be left out, and the fields that
    # were actually sent are read from model_fields_set. That is what tells
    # "not sent" (keep) apart from "sent as null" (clear), which plain keyword
    # defaults cannot. Whether null is allowed is decided by WorkItem itself.
    title: str | None = None
    description: str | None = None
    deadline: Annotated[
        date | None,
        Field(description="The date the work is due by, not when it will be done."),
    ] = None
    estimate_minutes: int | None = None
    status: Annotated[
        Status | None,
        Field(
            description=(
                "done to complete it, active or inbox to reopen it, cancelled "
                "when the user decides against it."
            )
        ),
    ] = None
    kind: Kind | None = None
    importance: Importance | None = None
    tags: Annotated[
        list[str] | None,
        Field(
            description=(
                "Replaces the whole list of tags. To add or remove one, start "
                "from the tags query_workitems returned for this item."
            )
        ),
    ] = None
    parent_id: str | None = None


def update_workitem(
    id: Annotated[
        str,
        Field(
            description=(
                "The item's id, exactly as returned by query_workitems or "
                "capture_workitem."
            )
        ),
    ],
    changes: WorkItemChanges,
    ctx: Context,
) -> dict[str, Any]:
    """Change an existing work item: rename it, move its deadline, add detail,
    complete it, reopen it or cancel it. Returns the item as it now stands.

    Only use an id returned by query_workitems or capture_workitem. Never invent
    or guess one. When the user names the item by its words ("the budget one"),
    call query_workitems first; if more than one item could be meant, ask which.

    Resolve relative dates such as "Friday" only when their meaning is
    unambiguous from the current date and user timezone.

    If the update fails, nothing was changed.
    """
    sent = changes.model_dump(include=changes.model_fields_set)
    if not sent:
        raise ToolError("No changes were sent. Include at least one field.")

    user_id = get_authenticated_user_id(ctx)
    repository = WorkItemRepository()

    try:
        before = repository.get(user_id, id)
    except WorkItemNotFound:
        # Worded for the model: the likely cause is an id it made up or
        # mistyped, and the fix is to look it up rather than retry.
        raise ToolError(
            f"No work item with id {id}. Use query_workitems to find the right id."
        ) from None

    try:
        after = apply_changes(before, sent)
    except (ValidationError, ValueError) as error:
        raise ToolError(f"Invalid change, nothing was updated: {error}") from None

    # Only a parent that was sent is checked: one already stored was accepted
    # by capture, and re-checking it would block unrelated edits to the child.
    # Cycles deeper than self-parenting are not checked yet.
    if "parent_id" in sent and after.parent_id is not None:
        try:
            repository.get(user_id, after.parent_id)
        except WorkItemNotFound:
            raise ToolError(
                f"No work item with id {after.parent_id} to use as parent, "
                "nothing was updated. Use query_workitems to find the right id."
            ) from None

    try:
        repository.update(user_id, before, after)
    except WorkItemChanged:
        raise ToolError(
            "The item changed while this update was being made, so it was not "
            "applied. Read it again with query_workitems and retry if still needed."
        ) from None

    # Field names only: the values are the user's content.
    logger.info("Updated work item id=%s fields=%s", id, sorted(sent))

    return {"item": after.model_dump(mode="json")}
