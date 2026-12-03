"""Tests for the update_workitem tool, called through the MCP server.

Going through MCPServer.call_tool rather than the function is the point: the
difference between a field left out and a field sent as null only exists in
the JSON the client sends, and it is the SDK that turns that JSON into
WorkItemChanges.
"""

import asyncio
from datetime import date

import pytest
from botocore.exceptions import ClientError
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from jarvis.domain import Status
from jarvis.interface.tools import update
from jarvis.storage.mapping import to_item
from jarvis.storage.work_items import WorkItemRepository


@pytest.fixture
def call(fake_table, user_id, monkeypatch):
    """Return a function that calls update_workitem as a client would."""
    monkeypatch.setattr(update, "get_authenticated_user_id", lambda ctx: user_id)
    monkeypatch.setattr(
        update, "WorkItemRepository", lambda: WorkItemRepository(fake_table)
    )
    server = MCPServer("test")
    server.add_tool(update.update_workitem)

    def run(arguments):
        result = asyncio.run(server.call_tool("update_workitem", arguments))
        return result.structured_content["item"]

    return run


@pytest.fixture
def stored(fake_table, user_id):
    def store(item):
        attributes = to_item(user_id, item)
        fake_table.stored[(attributes["pk"], attributes["sk"])] = attributes
        return item

    return store


def test_updates_one_field_and_returns_the_item(call, stored, work_item_factory):
    item = stored(work_item_factory(title="Presupuesto"))

    result = call({"id": item.id, "changes": {"deadline": "2026-12-04"}})

    assert result["deadline"] == "2026-12-04"
    assert result["title"] == "Presupuesto"


def test_a_field_left_out_keeps_its_value(call, stored, work_item_factory):
    item = stored(work_item_factory(description="Cocina", deadline=date(2026, 12, 4)))

    result = call({"id": item.id, "changes": {"title": "Otro"}})

    assert result["description"] == "Cocina"
    assert result["deadline"] == "2026-12-04"


def test_null_clears_the_field(call, stored, work_item_factory):
    item = stored(work_item_factory(deadline=date(2026, 12, 4)))

    result = call({"id": item.id, "changes": {"deadline": None}})

    assert result["deadline"] is None


def test_completing_and_reopening(call, stored, work_item_factory, fake_table):
    item = stored(work_item_factory(status=Status.ACTIVE))

    done = call({"id": item.id, "changes": {"status": "done"}})
    assert done["completed_at"] is not None

    # The fake does not apply writes, so store what was written to read it back.
    written = fake_table.calls[-1]["Item"]
    fake_table.stored[(written["pk"], written["sk"])] = written

    reopened = call({"id": item.id, "changes": {"status": "active"}})
    assert reopened["completed_at"] is None


def test_an_unknown_id_is_an_error_that_points_to_the_search(call, fake_table):
    with pytest.raises(ToolError, match="query_workitems"):
        call({"id": "invented", "changes": {"title": "Otro"}})

    assert fake_table.calls == []


@pytest.mark.parametrize(
    "changes",
    [{"title": None}, {"status": None}, {"estimate_minutes": 0}, {"tags": None}],
)
def test_an_invalid_change_is_an_error_and_writes_nothing(
    call, stored, work_item_factory, fake_table, changes
):
    item = stored(work_item_factory())

    with pytest.raises(ToolError, match="nothing was updated"):
        call({"id": item.id, "changes": changes})

    assert fake_table.calls == []


def test_a_parent_that_exists_is_accepted(call, stored, work_item_factory):
    parent = stored(work_item_factory(title="Mudanza"))
    child = stored(work_item_factory(title="Contratar el camión"))

    result = call({"id": child.id, "changes": {"parent_id": parent.id}})

    assert result["parent_id"] == parent.id


def test_an_unknown_parent_is_an_error_and_writes_nothing(
    call, stored, work_item_factory, fake_table
):
    item = stored(work_item_factory())

    with pytest.raises(ToolError, match="to use as parent"):
        call({"id": item.id, "changes": {"parent_id": "invented"}})

    assert fake_table.calls == []


def test_an_item_cannot_become_its_own_parent(
    call, stored, work_item_factory, fake_table
):
    item = stored(work_item_factory())

    with pytest.raises(ToolError, match="own parent"):
        call({"id": item.id, "changes": {"parent_id": item.id}})

    assert fake_table.calls == []


def test_clearing_the_parent_needs_no_lookup(
    call, stored, work_item_factory, fake_table
):
    item = stored(work_item_factory(parent_id="old-parent"))

    result = call({"id": item.id, "changes": {"parent_id": None}})

    assert result["parent_id"] is None
    assert len(fake_table.get_calls) == 1


def test_no_changes_is_an_error(call, stored, work_item_factory, fake_table):
    item = stored(work_item_factory())

    with pytest.raises(ToolError, match="No changes"):
        call({"id": item.id, "changes": {}})

    assert fake_table.calls == []


def test_a_concurrent_change_is_reported_not_overwritten(
    call, stored, work_item_factory, fake_table, monkeypatch
):
    item = stored(work_item_factory())

    def rejected_put(**kwargs):
        raise ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException", "Message": ""}},
            "PutItem",
        )

    monkeypatch.setattr(fake_table, "put_item", rejected_put)

    with pytest.raises(ToolError, match="changed while"):
        call({"id": item.id, "changes": {"title": "Otro"}})


def test_the_model_never_sees_completed_at_or_ids_it_cannot_change():
    server = MCPServer("test")
    server.add_tool(update.update_workitem)
    tool = asyncio.run(server.list_tools())[0]

    changes = tool.input_schema["$defs"]["WorkItemChanges"]["properties"]
    assert not {"id", "created_at", "updated_at", "completed_at"} & changes.keys()
    assert set(tool.input_schema["properties"]) == {"id", "changes"}
