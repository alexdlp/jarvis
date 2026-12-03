from __future__ import annotations

from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
from boto3.dynamodb.conditions import Key

from jarvis.domain import Kind, Status, WorkItem
from jarvis.storage.dynamodb import (
    PersistenceError,
    WorkItemAlreadyExists,
    WorkItemChanged,
    WorkItemNotFound,
    create_table,
)
from jarvis.storage.mapping import to_item, from_item, partition_key, sort_key

# DynamoDB's answer when a ConditionExpression does not hold: an existing key on
# create, an item that moved since it was read on update.
_CONDITION_FAILED = "ConditionalCheckFailedException"


class WorkItemRepository:
    """Reads and writes work items."""

    def __init__(self, table: Any = None) -> None:
        self._table = table if table is not None else create_table()

    def create(self, user_id: str, item: WorkItem) -> WorkItem:
        """Store a new work item and return it.

        Raises:
            WorkItemAlreadyExists: If that user already has an item with this id.
            PersistenceError: If the write fails for any other reason.
        """
        try:
            self._table.put_item(
                Item=to_item(user_id, item),
                # Without this a put replaces whatever shares the key, so a
                # repeated id would destroy an existing item instead of failing.
                ConditionExpression=(
                    "attribute_not_exists(pk) AND attribute_not_exists(sk)"
                ),
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == _CONDITION_FAILED:
                raise WorkItemAlreadyExists(item.id) from error

            raise PersistenceError(f"Could not store work item {item.id}") from error
        except BotoCoreError as error:
            # ClientError covers what DynamoDB answers; BotoCoreError covers
            # never reaching it — missing credentials, no endpoint, a dropped
            # connection. Both are chained so the original reaches the logs.
            raise PersistenceError(f"Could not store work item {item.id}") from error

        return item

    def get(self, user_id: str, item_id: str) -> WorkItem:
        """Return one of the user's work items by id.

        Raises:
            WorkItemNotFound: If that user has no item with this id. Another
                user's item with the same id is not found either: the key
                starts with the caller's partition.
            PersistenceError: If DynamoDB cannot complete the read.
        """
        try:
            response = self._table.get_item(
                Key={"pk": partition_key(user_id), "sk": sort_key(item_id)},
                # Read what was just written, as list_for_user does.
                ConsistentRead=True,
            )
        except (ClientError, BotoCoreError) as error:
            raise PersistenceError(f"Could not read work item {item_id}") from error

        if "Item" not in response:
            raise WorkItemNotFound(item_id)

        return from_item(response["Item"])

    def update(self, user_id: str, before: WorkItem, after: WorkItem) -> WorkItem:
        """Replace `before` with `after`, unless the stored item moved meanwhile.

        The whole item is written rather than the changed attributes, so the
        status index keys are recomputed by to_item. A partial UpdateItem that
        changed status without them would leave done work listed as open.

        updated_at serves as the version: the write only lands if the stored
        item still carries the updated_at that was read. A model can fire two
        calls at the same item in one turn, and without this the second would
        silently undo the first.

        Raises:
            ValueError: If `before` and `after` are not the same item.
            WorkItemChanged: If the stored item no longer matches `before`, or
                no longer exists.
            PersistenceError: If the write fails for any other reason.
        """
        if before.id != after.id:
            raise ValueError("before and after must be the same work item")

        try:
            self._table.put_item(
                Item=to_item(user_id, after),
                ConditionExpression="attribute_exists(pk) AND updated_at = :expected",
                ExpressionAttributeValues={
                    ":expected": to_item(user_id, before)["updated_at"],
                },
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == _CONDITION_FAILED:
                raise WorkItemChanged(after.id) from error

            raise PersistenceError(f"Could not update work item {after.id}") from error
        except BotoCoreError as error:
            raise PersistenceError(f"Could not update work item {after.id}") from error

        return after

    def list_for_user(self, user_id: str, kind: Kind | None = None, statuses: set[Status] | None = None) -> list[WorkItem]:
        """Return the user's work items matching the optional filters.
        
        Filters are independent:
        - kind=None accpets anu item kind.
        - statuses=None accepts any status.
        - statuses=set() accepts no statuses.
        
        Raises:
            PersistenceError: If DynamoDB cannot complete the query.
        """

        # An empty set accepts no statuses, so no AWS request is necessary.
        if statuses is not None and not statuses:
            return []

        # Query the base table to retrieve every field in the domain model.
        # The partition restricts reads to this user, while the ITEM# prefix
        # excludes other entity types stored in the same partition.
        query_parameters: dict[str, Any] = {
            "KeyConditionExpression": (
                Key("pk").eq(partition_key(user_id))
                & Key("sk").begins_with("ITEM#")
            ),

            # Include completed writes when querying immediately after capture.
            "ConsistentRead": True,
        }

        # Collect matching items across every page returned by DynamoDB.
        items: list[WorkItem] = []

        try:
            while True:
                # Unpack the query parameters into keyword arguments.
                # A response may contain only part of the complete result.
                response = self._table.query(**query_parameters)

                for attributes in response.get("Items", []):
                    # Convert the stored attributes into a domain object.
                    item = from_item(attributes)

                    # Apply kind and status filters independently.
                    # None means that the corresponding filter is unrestricted.
                    if kind is not None and item.kind != kind:
                        continue

                    if statuses is not None and item.status not in statuses:
                        continue

                    items.append(item)

                # Continue until DynamoDB reports that no further page remains.
                # Finding no matches on one page does not end the query.
                last_key = response.get("LastEvaluatedKey")

                if not last_key:
                    break

                # Preserve the query and resume after the previous page.
                query_parameters["ExclusiveStartKey"] = last_key

        except (ClientError, BotoCoreError) as error:
            # Preserve the repository's error contract and chain the cause.
            # Never return a partial result as though the query had completed.
            raise PersistenceError(
                "Could not retrieve work items"
            ) from error

        # Filtering in Python reduces the returned collection, but does not
        # reduce the amount of data DynamoDB had to read.
        return items