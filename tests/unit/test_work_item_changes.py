"""Tests for the rules that apply a set of changes to a work item."""

from datetime import date

import pytest
from pydantic import ValidationError

from jarvis.domain import Status, apply_changes


@pytest.fixture
def frozen_now(monkeypatch, fixed_moment):
    """Make "now" inside the domain a known instant, later than the item's."""
    later = fixed_moment.replace(hour=fixed_moment.hour + 1)
    monkeypatch.setattr("jarvis.domain.work_item.now", lambda: later)
    return later


def test_changes_only_the_given_fields(work_item_factory, frozen_now):
    item = work_item_factory(description="Cocina", deadline=date(2026, 12, 15))

    updated = apply_changes(item, {"title": "Presupuesto cocina"})

    assert updated.title == "Presupuesto cocina"
    assert updated.description == "Cocina"
    assert updated.deadline == date(2026, 12, 15)


def test_none_clears_a_field_that_allows_it(work_item_factory, frozen_now):
    item = work_item_factory(deadline=date(2026, 12, 15))

    updated = apply_changes(item, {"deadline": None})

    assert updated.deadline is None


def test_every_change_moves_updated_at(work_item_factory, frozen_now):
    item = work_item_factory()

    updated = apply_changes(item, {"title": "Otro"})

    assert updated.updated_at == frozen_now
    assert updated.created_at == item.created_at


def test_completing_records_when(work_item_factory, frozen_now):
    item = work_item_factory(status=Status.ACTIVE)

    updated = apply_changes(item, {"status": Status.DONE})

    assert updated.completed_at == frozen_now


def test_completing_again_keeps_the_original_completion(
    work_item_factory, frozen_now, fixed_moment
):
    # Editing the title of finished work must not move when it was finished.
    item = work_item_factory(status=Status.DONE, completed_at=fixed_moment)

    updated = apply_changes(item, {"status": Status.DONE, "title": "Otro"})

    assert updated.completed_at == fixed_moment


@pytest.mark.parametrize("status", [Status.ACTIVE, Status.INBOX, Status.CANCELLED])
def test_leaving_done_clears_the_completion(
    work_item_factory, frozen_now, fixed_moment, status
):
    item = work_item_factory(status=Status.DONE, completed_at=fixed_moment)

    updated = apply_changes(item, {"status": status})

    assert updated.completed_at is None


def test_does_not_modify_the_original(work_item_factory, frozen_now):
    item = work_item_factory()

    apply_changes(item, {"title": "Otro"})

    assert item.title == "Aprender CUDA"


@pytest.mark.parametrize(
    "changes",
    [
        {"title": ""},
        {"title": None},
        {"status": None},
        {"estimate_minutes": 0},
        {"status": "finished"},
    ],
)
def test_an_invalid_change_is_rejected(work_item_factory, frozen_now, changes):
    with pytest.raises(ValidationError):
        apply_changes(work_item_factory(), changes)


@pytest.mark.parametrize("field", ["id", "created_at", "completed_at", "updated_at"])
def test_fields_owned_by_jarvis_cannot_be_changed(
    work_item_factory, frozen_now, field
):
    with pytest.raises(ValueError, match=field):
        apply_changes(work_item_factory(), {field: None})


def test_an_item_cannot_be_its_own_parent(work_item_factory, frozen_now):
    item = work_item_factory()

    with pytest.raises(ValueError, match="own parent"):
        apply_changes(item, {"parent_id": item.id})
