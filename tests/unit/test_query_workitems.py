"""Tests for the query_workitems tool: text search, filters and response shape."""

from datetime import date

import pytest

from jarvis.domain import Kind, Status
from jarvis.interface.tools import query
from jarvis.storage.mapping import OPEN_STATUSES, to_item
from jarvis.storage.work_items import WorkItemRepository


@pytest.fixture
def stored(fake_table, user_id, monkeypatch):
    """Store work items in the fake table and point the tool at it.

    The tool reads the user from the request token and builds its own
    repository, so both are replaced here: the search runs without AWS.
    """
    monkeypatch.setattr(query, "get_authenticated_user_id", lambda ctx: user_id)
    monkeypatch.setattr(
        query, "WorkItemRepository", lambda: WorkItemRepository(fake_table)
    )

    def store(*items):
        fake_table.query_pages = [
            {"Items": [to_item(user_id, item) for item in items]}
        ]
        return items

    return store


def titles(response) -> list[str]:
    return [item["title"] for item in response["items"]]


def test_matches_text_in_the_title(stored, work_item_factory):
    stored(
        work_item_factory(title="Enviar presupuesto a Marta"),
        work_item_factory(title="Comprar pan"),
    )

    response = query.query_workitems(ctx=None, text="presupuesto")

    assert titles(response) == ["Enviar presupuesto a Marta"]


def test_matches_text_in_the_description(stored, work_item_factory):
    stored(
        work_item_factory(title="Llamar a Marta", description="Por el presupuesto"),
        work_item_factory(title="Comprar pan"),
    )

    response = query.query_workitems(ctx=None, text="presupuesto")

    assert titles(response) == ["Llamar a Marta"]


@pytest.mark.parametrize("text", ["PRESUPUESTO", "presupuésto", "  presupuesto  "])
def test_ignores_case_accents_and_surrounding_spaces(
    stored, work_item_factory, text
):
    stored(work_item_factory(title="Presupuesto de la reforma"))

    response = query.query_workitems(ctx=None, text=text)

    assert titles(response) == ["Presupuesto de la reforma"]


def test_accents_in_stored_text_do_not_block_a_match(stored, work_item_factory):
    stored(work_item_factory(title="Reunión con el contador"))

    response = query.query_workitems(ctx=None, text="reunion")

    assert titles(response) == ["Reunión con el contador"]


def test_no_match_returns_an_empty_list(stored, work_item_factory):
    stored(work_item_factory(title="Comprar pan"))

    response = query.query_workitems(ctx=None, text="presupuesto")

    assert response["items"] == []
    assert response["total"] == 0


def test_several_matches_are_all_returned(stored, work_item_factory):
    stored(
        work_item_factory(title="Presupuesto cocina"),
        work_item_factory(title="Presupuesto baño"),
    )

    response = query.query_workitems(ctx=None, text="presupuesto")

    assert sorted(titles(response)) == ["Presupuesto baño", "Presupuesto cocina"]


def test_without_text_or_filters_returns_everything(stored, work_item_factory):
    stored(
        work_item_factory(title="Comprar pan", status=Status.DONE),
        work_item_factory(title="Llamar a Marta"),
    )

    response = query.query_workitems(ctx=None)

    assert sorted(titles(response)) == ["Comprar pan", "Llamar a Marta"]


def test_text_combines_with_the_status_filter(stored, work_item_factory):
    stored(
        work_item_factory(title="Presupuesto cocina", status=Status.ACTIVE),
        work_item_factory(title="Presupuesto baño", status=Status.DONE),
        work_item_factory(title="Comprar pan", status=Status.ACTIVE),
    )

    response = query.query_workitems(
        ctx=None, text="presupuesto", statuses=sorted(OPEN_STATUSES)
    )

    assert titles(response) == ["Presupuesto cocina"]


def test_text_combines_with_the_kind_filter(stored, work_item_factory):
    stored(
        work_item_factory(title="Presupuesto cocina", kind=Kind.PROJECT),
        work_item_factory(title="Presupuesto baño", kind=Kind.TASK),
    )

    response = query.query_workitems(ctx=None, text="presupuesto", kind=Kind.PROJECT)

    assert titles(response) == ["Presupuesto cocina"]


def test_an_empty_status_list_means_no_status_filter(stored, work_item_factory):
    # A model that sends [] means "I am not filtering", not "match nothing".
    stored(work_item_factory(title="Comprar pan"))

    response = query.query_workitems(ctx=None, statuses=[])

    assert titles(response) == ["Comprar pan"]


def test_results_are_capped_and_the_total_says_how_many_matched(
    stored, work_item_factory
):
    stored(*[work_item_factory(title=f"Tarea {n}") for n in range(25)])

    response = query.query_workitems(ctx=None)

    assert len(response["items"]) == query.MAX_RESULTS
    assert response["total"] == 25


def test_each_result_carries_only_the_fields_needed_to_pick_one(
    stored, work_item_factory
):
    parent = work_item_factory(title="Reforma", kind=Kind.PROJECT)
    child = work_item_factory(
        title="Presupuesto cocina",
        description="Texto largo que no hace falta devolver",
        deadline=date(2026, 12, 15),
        parent_id=parent.id,
        tags=["casa"],
    )
    stored(child)

    response = query.query_workitems(ctx=None, text="presupuesto")

    assert response["items"] == [
        {
            "id": child.id,
            "title": "Presupuesto cocina",
            "kind": "task",
            "status": "inbox",
            "deadline": "2026-12-15",
            "parent_id": parent.id,
            "tags": ["casa"],
        }
    ]
