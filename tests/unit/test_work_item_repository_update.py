"""Tests for reading one work item and writing back a changed version."""

import pytest
from botocore.exceptions import ClientError

from jarvis.domain import Status, apply_changes
from jarvis.storage.dynamodb import (
    PersistenceError,
    WorkItemChanged,
    WorkItemNotFound,
)
from jarvis.storage.mapping import to_item
from jarvis.storage.work_items import WorkItemRepository


def client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": ""}}, "PutItem")


def store(fake_table, user_id, item):
    attributes = to_item(user_id, item)
    fake_table.stored[(attributes["pk"], attributes["sk"])] = attributes


def test_get_returns_the_stored_item(fake_table, user_id, work_item_factory):
    item = work_item_factory()
    store(fake_table, user_id, item)

    assert WorkItemRepository(fake_table).get(user_id, item.id) == item


def test_get_reads_consistently_by_the_users_key(
    fake_table, user_id, work_item_factory
):
    item = work_item_factory()
    store(fake_table, user_id, item)

    WorkItemRepository(fake_table).get(user_id, item.id)

    assert fake_table.get_calls[0]["Key"] == {
        "pk": f"U#{user_id}",
        "sk": f"ITEM#{item.id}",
    }
    assert fake_table.get_calls[0]["ConsistentRead"] is True


def test_get_does_not_find_another_users_item(fake_table, user_id, work_item_factory):
    item = work_item_factory()
    store(fake_table, "someone-else", item)

    with pytest.raises(WorkItemNotFound):
        WorkItemRepository(fake_table).get(user_id, item.id)


def test_get_turns_a_dynamodb_failure_into_a_persistence_error(
    fake_table, user_id
):
    fake_table.error = client_error("AccessDeniedException")

    with pytest.raises(PersistenceError) as raised:
        WorkItemRepository(fake_table).get(user_id, "any")

    assert not isinstance(raised.value, WorkItemNotFound)


def test_update_writes_the_new_version_with_fresh_index_keys(
    fake_table, user_id, work_item_factory
):
    before = work_item_factory(status=Status.ACTIVE)
    after = apply_changes(before, {"status": Status.DONE})

    WorkItemRepository(fake_table).update(user_id, before, after)

    written = fake_table.calls[0]["Item"]
    assert written == to_item(user_id, after)
    # The status index must move with the status, or done work stays "open".
    assert written["status_pk"] == f"U#{user_id}#closed"


def test_update_only_writes_if_nobody_changed_the_item_meanwhile(
    fake_table, user_id, work_item_factory
):
    before = work_item_factory()
    after = apply_changes(before, {"title": "Otro"})

    WorkItemRepository(fake_table).update(user_id, before, after)

    call = fake_table.calls[0]
    assert call["ConditionExpression"] == (
        "attribute_exists(pk) AND updated_at = :expected"
    )
    assert call["ExpressionAttributeValues"] == {
        ":expected": to_item(user_id, before)["updated_at"]
    }


def test_a_failed_condition_means_the_item_changed(
    fake_table, user_id, work_item_factory
):
    fake_table.error = client_error("ConditionalCheckFailedException")
    before = work_item_factory()

    with pytest.raises(WorkItemChanged):
        WorkItemRepository(fake_table).update(
            user_id, before, apply_changes(before, {"title": "Otro"})
        )


def test_update_refuses_to_write_a_different_item(
    fake_table, user_id, work_item_factory
):
    with pytest.raises(ValueError):
        WorkItemRepository(fake_table).update(
            user_id, work_item_factory(), work_item_factory()
        )

    assert fake_table.calls == []
