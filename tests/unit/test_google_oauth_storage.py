"""Tests for reading the user's stored Google connection."""

import pytest
from botocore.exceptions import ClientError

from jarvis.storage import google_oauth
from jarvis.storage.dynamodb import PersistenceError


@pytest.fixture
def table(fake_table, monkeypatch):
    """Make the storage functions use the in-memory table."""
    monkeypatch.setattr(google_oauth, "create_table", lambda: fake_table)
    return fake_table


def test_reads_the_key_the_callback_writes(table, user_id):
    google_oauth.has_google_credentials(user_id)

    assert table.get_calls[0]["Key"] == {"pk": f"U#{user_id}", "sk": "INT#google"}


def test_does_not_read_the_tokens(table, user_id):
    google_oauth.has_google_credentials(user_id)

    assert table.get_calls[0]["ProjectionExpression"] == "pk"


def test_true_when_the_item_exists(table, user_id):
    table.get_response = {"Item": {"pk": f"U#{user_id}"}}

    assert google_oauth.has_google_credentials(user_id) is True


def test_false_when_the_item_is_missing(table, user_id):
    assert google_oauth.has_google_credentials(user_id) is False


def test_aws_failures_become_persistence_errors(table, user_id):
    table.error = ClientError({"Error": {"Code": "AccessDeniedException", "Message": ""}}, "GetItem")

    with pytest.raises(PersistenceError):
        google_oauth.has_google_credentials(user_id)
