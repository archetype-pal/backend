from django.db import IntegrityError, transaction
import pytest

from apps.common.models import Date
from apps.common.tests.factories import DateFactory
from apps.common.tests.query_counts import assert_query_count_constant
from apps.manuscripts.models import Text, TextItemPart
from apps.manuscripts.tests.factories import ItemPartFactory, TextFactory, TextItemPartFactory

pytestmark = pytest.mark.django_db

TEXTS_URL = "/api/v1/manuscripts/management/texts/"
LINKS_URL = "/api/v1/manuscripts/management/text-item-parts/"
DATES_URL = "/api/v1/management/common/dates/"


def test_the_database_refuses_a_text_name_that_differs_only_in_case():
    TextFactory(name="Charter of King David")

    with pytest.raises(IntegrityError), transaction.atomic():
        TextFactory(name="charter of KING david")


def test_the_database_refuses_the_same_text_twice_in_one_item_part():
    link = TextItemPartFactory()

    with pytest.raises(IntegrityError), transaction.atomic():
        TextItemPartFactory(text=link.text, item_part=link.item_part)


def test_a_text_is_created_then_found_by_name_with_its_item_part_count(management_client):
    date = DateFactory(date="1124x1153")

    response = management_client.post(TEXTS_URL, {"name": "  Charter of King David ", "date": date.pk}, format="json")

    assert response.status_code == 201, response.data
    assert response.data == {
        "id": response.data["id"],
        "name": "Charter of King David",
        "date": date.pk,
        "date_display": "1124x1153",
        "probable_dates": [],
        "dating_notes": "",
        "item_part_count": 0,
    }
    text = Text.objects.get(pk=response.data["id"])
    TextItemPartFactory.create_batch(2, text=text)
    TextFactory(name="Gospel book")
    found = management_client.get(TEXTS_URL, {"search": "king david"})
    assert [(row["id"], row["item_part_count"]) for row in found.data["results"]] == [(text.pk, 2)]


def test_the_text_list_is_by_name(management_client):
    for name in ("b text", "c text", "a text"):
        TextFactory(name=name)

    response = management_client.get(TEXTS_URL)

    assert [row["name"] for row in response.data["results"]] == ["a text", "b text", "c text"]
    assert_query_count_constant(management_client, TEXTS_URL, TextItemPartFactory.create_batch)


def test_a_text_name_taken_in_another_case_is_refused(management_client):
    TextFactory(name="Charter")
    other = TextFactory(name="Brieve")

    created = management_client.post(TEXTS_URL, {"name": "CHARTER"}, format="json")
    renamed = management_client.patch(f"{TEXTS_URL}{other.pk}/", {"name": "charter"}, format="json")
    recased = management_client.patch(f"{TEXTS_URL}{other.pk}/", {"name": "BRIEVE"}, format="json")

    assert created.status_code == 400
    assert renamed.status_code == 400
    assert created.data["name"] == renamed.data["name"] == ["A text with this name already exists."]
    assert recased.status_code == 200, recased.data
    assert Text.objects.count() == 2


def test_a_text_is_renamed_and_redated_and_keeps_its_count(management_client):
    link = TextItemPartFactory()
    date = DateFactory(date="c. 1150")

    response = management_client.patch(
        f"{TEXTS_URL}{link.text_id}/", {"name": "Renamed", "date": date.pk}, format="json"
    )

    assert response.status_code == 200, response.data
    assert (response.data["name"], response.data["date_display"], response.data["item_part_count"]) == (
        "Renamed",
        "c. 1150",
        1,
    )
    detail = management_client.get(f"{TEXTS_URL}{link.text_id}/")
    assert (detail.data["name"], detail.data["date"]) == ("Renamed", date.pk)


def test_a_text_still_in_an_item_part_cannot_be_deleted(management_client):
    link = TextItemPartFactory()
    unused = TextFactory()

    response = management_client.delete(f"{TEXTS_URL}{link.text_id}/")

    assert response.status_code == 409
    assert response.data["detail"] == "Cannot delete: still referenced by 1 text in an item part."
    assert management_client.delete(f"{TEXTS_URL}{unused.pk}/").status_code == 204
    assert list(Text.objects.values_list("pk", flat=True)) == [link.text_id]


def test_a_text_is_added_to_an_item_part_edited_and_removed(management_client):
    part = ItemPartFactory()
    text = TextFactory(date=None)
    copy_date = DateFactory(date="s. xiii in.")
    TextItemPartFactory()

    created = management_client.post(
        LINKS_URL,
        {"item_part": part.pk, "text": text.pk, "copy_date": copy_date.pk, "locus": "ff. 1r-2v"},
        format="json",
    )

    assert created.status_code == 201, created.data
    link_id = created.data["id"]
    assert created.data == {
        "id": link_id,
        "item_part": part.pk,
        "text": text.pk,
        "text_name": text.name,
        "text_date": None,
        "text_date_display": None,
        "text_probable_dates": [],
        "text_dating_notes": "",
        "copy_date": copy_date.pk,
        "copy_date_display": "s. xiii in.",
        "locus": "ff. 1r-2v",
    }
    by_part = management_client.get(LINKS_URL, {"item_part": part.pk})
    by_text = management_client.get(LINKS_URL, {"text": text.pk})
    assert [row["id"] for row in by_part.data["results"]] == [row["id"] for row in by_text.data["results"]] == [link_id]

    edited = management_client.patch(f"{LINKS_URL}{link_id}/", {"copy_date": None, "locus": "f. 3r"}, format="json")

    assert edited.status_code == 200, edited.data
    assert (edited.data["copy_date"], edited.data["copy_date_display"], edited.data["locus"]) == (None, None, "f. 3r")
    assert management_client.delete(f"{LINKS_URL}{link_id}/").status_code == 204
    assert Text.objects.filter(pk=text.pk).exists()


def test_the_same_text_twice_in_an_item_part_is_refused(management_client):
    link = TextItemPartFactory()

    response = management_client.post(LINKS_URL, {"item_part": link.item_part_id, "text": link.text_id}, format="json")

    assert response.status_code == 400
    assert TextItemPart.objects.count() == 1


def test_a_text_cannot_be_moved_to_another_item_part(management_client):
    link = TextItemPartFactory()
    part_id = link.item_part_id

    response = management_client.patch(f"{LINKS_URL}{link.pk}/", {"item_part": ItemPartFactory().pk}, format="json")

    assert response.status_code == 400
    assert response.data["item_part"] == ["A text cannot be moved to another item part."]
    link.refresh_from_db()
    assert link.item_part_id == part_id


def test_deleting_an_item_part_removes_its_links_but_keeps_the_texts(management_client):
    link = TextItemPartFactory()

    response = management_client.delete(f"/api/v1/manuscripts/management/item-parts/{link.item_part_id}/")

    assert response.status_code == 204
    assert not TextItemPart.objects.exists()
    assert Text.objects.filter(pk=link.text_id).exists()


def test_a_date_that_a_text_or_a_copy_uses_cannot_be_deleted(management_client):
    text_date = DateFactory()
    copy_date = DateFactory()
    TextFactory(date=text_date)
    TextItemPartFactory.create_batch(2, copy_date=copy_date)

    text_response = management_client.delete(f"{DATES_URL}{text_date.pk}/")
    copy_response = management_client.delete(f"{DATES_URL}{copy_date.pk}/")

    assert (text_response.status_code, copy_response.status_code) == (409, 409)
    assert text_response.data["detail"] == "Cannot delete: still referenced by 1 text."
    assert copy_response.data["detail"] == "Cannot delete: still referenced by 2 texts in item parts."
    assert Date.objects.filter(pk__in=[text_date.pk, copy_date.pk]).count() == 2


def _add_links(part):
    def add(count: int) -> None:
        for _ in range(count):
            TextItemPartFactory(item_part=part, copy_date=DateFactory())

    return add


def test_the_workspace_lists_the_texts_of_each_part(management_client):
    part = ItemPartFactory()
    link = TextItemPartFactory(item_part=part, text=TextFactory(date=None), locus="f. 1r")
    url = f"/api/v1/manuscripts/management/historical-items/{part.historical_item_id}/"

    response = management_client.get(url)

    assert response.status_code == 200
    assert response.data["item_parts"][0]["texts"] == [
        {
            "id": link.pk,
            "item_part": part.pk,
            "text": link.text_id,
            "text_name": link.text.name,
            "text_date": None,
            "text_date_display": None,
            "text_probable_dates": [],
            "text_dating_notes": "",
            "copy_date": None,
            "copy_date_display": None,
            "locus": "f. 1r",
        }
    ]
    assert_query_count_constant(management_client, url, _add_links(part))


def test_the_public_part_lists_its_texts_in_the_order_they_were_added(api_client):
    part = ItemPartFactory()
    dated = TextItemPartFactory(
        item_part=part,
        text=TextFactory(name="Zeta", date=DateFactory(date="1153x1165")),
        copy_date=DateFactory(date="s. xiii in."),
        locus="ff. 1r-2v",
    )
    undated = TextItemPartFactory(item_part=part, text=TextFactory(name="Alpha", date=None))
    TextItemPartFactory()

    response = api_client.get(f"/api/v1/manuscripts/item-parts/{part.pk}/")

    assert response.status_code == 200
    assert response.data["texts"] == [
        {
            "id": dated.pk,
            "locus": "ff. 1r-2v",
            "copy_date": "s. xiii in.",
            "text": {
                "id": dated.text_id,
                "name": "Zeta",
                "date": "1153x1165",
                "probable_dates": [],
                "dating_notes": "",
            },
        },
        {
            "id": undated.pk,
            "locus": "",
            "copy_date": None,
            "text": {"id": undated.text_id, "name": "Alpha", "date": None, "probable_dates": [], "dating_notes": ""},
        },
    ]


def test_the_public_part_does_not_query_once_per_text(api_client):
    part = ItemPartFactory()

    assert_query_count_constant(api_client, f"/api/v1/manuscripts/item-parts/{part.pk}/", _add_links(part))
