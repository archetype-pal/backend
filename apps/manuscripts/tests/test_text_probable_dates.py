from typing import cast

import pytest

from apps.common.models import Date
from apps.common.tests.factories import DateFactory
from apps.common.tests.query_counts import assert_query_count_constant
from apps.manuscripts.models import ItemPart, Text, TextItemPart
from apps.manuscripts.tests.factories import ItemPartFactory, TextFactory, TextItemPartFactory

pytestmark = pytest.mark.django_db

TEXTS_URL = "/api/v1/manuscripts/management/texts/"
LINKS_URL = "/api/v1/manuscripts/management/text-item-parts/"


def _date(label: str, low: int, high: int) -> Date:
    return cast(Date, DateFactory(date=label, min_weight=low, max_weight=high))


def _dates_out_of_label_and_id_order() -> list[Date]:
    late = _date("a 1200x1250", 1200, 1250)
    early = _date("b 1100x1150", 1100, 1150)
    shorter = _date("c 1100x1120", 1100, 1120)
    same_years = _date("0 1200x1250", 1200, 1250)
    return [shorter, early, same_years, late]


def _text(management_client, probable_dates: list[Date], dating_notes: str = "") -> Text:
    text = cast(Text, TextFactory())
    response = management_client.patch(
        f"{TEXTS_URL}{text.pk}/",
        {"probable_dates": [date.pk for date in probable_dates], "dating_notes": dating_notes},
        format="json",
    )
    assert response.status_code == 200, response.data
    return text


def _probable_dates(management_client, text: Text) -> list[int]:
    return list(management_client.get(f"{TEXTS_URL}{text.pk}/").data["probable_dates"])


def test_a_text_is_created_with_probable_dates_listed_earliest_first_and_dating_notes(management_client):
    ordered = _dates_out_of_label_and_id_order()

    response = management_client.post(
        TEXTS_URL,
        {
            "name": "Charter of King David",
            "date": None,
            "probable_dates": [date.pk for date in reversed(ordered)],
            "dating_notes": "Witness list suggests the 1140s.",
        },
        format="json",
    )

    assert response.status_code == 201, response.data
    expected = [date.pk for date in ordered]
    assert (response.data["probable_dates"], response.data["dating_notes"]) == (
        expected,
        "Witness list suggests the 1140s.",
    )
    detail = management_client.get(f"{TEXTS_URL}{response.data['id']}/")
    assert (detail.data["probable_dates"], detail.data["dating_notes"]) == (
        expected,
        "Witness list suggests the 1140s.",
    )


def test_a_text_keeps_its_probable_dates_when_the_list_is_left_out(management_client):
    first, second = DateFactory(), DateFactory()
    text = _text(management_client, [first])
    url = f"{TEXTS_URL}{text.pk}/"

    assert management_client.patch(url, {"probable_dates": [second.pk]}, format="json").status_code == 200
    assert _probable_dates(management_client, text) == [second.pk]

    assert management_client.patch(url, {"name": "Renamed", "dating_notes": "New."}, format="json").status_code == 200
    assert _probable_dates(management_client, text) == [second.pk]

    assert management_client.patch(url, {"probable_dates": []}, format="json").status_code == 200
    assert _probable_dates(management_client, text) == []


def test_a_date_listed_twice_on_a_text_is_refused(management_client):
    text = _text(management_client, [])
    date = DateFactory()

    response = management_client.patch(f"{TEXTS_URL}{text.pk}/", {"probable_dates": [date.pk, date.pk]}, format="json")

    assert response.status_code == 400
    assert response.data == {"probable_dates": ["A probable date can be listed only once."]}
    assert _probable_dates(management_client, text) == []


def test_the_text_date_cannot_also_be_a_probable_date(management_client):
    other = DateFactory()
    text = _text(management_client, [other])
    url = f"{TEXTS_URL}{text.pk}/"

    listing_the_date = management_client.patch(url, {"probable_dates": [text.date_id]}, format="json")
    choosing_a_listed_date = management_client.patch(url, {"date": other.pk}, format="json")
    new_text = management_client.post(
        TEXTS_URL, {"name": "New text", "date": other.pk, "probable_dates": [other.pk]}, format="json"
    )

    for response in (listing_the_date, choosing_a_listed_date, new_text):
        assert response.status_code == 400
        assert response.data["probable_dates"] == ["A probable date cannot be the attributed date."]
    text_date_id = text.date_id
    text.refresh_from_db()
    assert text.date_id == text_date_id
    assert _probable_dates(management_client, text) == [other.pk]
    assert not Text.objects.filter(name="New text").exists()


def test_a_date_that_is_a_probable_text_date_cannot_be_deleted(management_client):
    date = DateFactory()
    _text(management_client, [date])

    response = management_client.delete(f"/api/v1/management/common/dates/{date.pk}/")

    assert response.status_code == 409
    assert response.data["detail"] == "Cannot delete: still referenced by 1 text probable date."
    assert Date.objects.filter(pk=date.pk).exists()


def test_deleting_a_text_removes_its_probable_dates_and_keeps_the_dates(management_client):
    date = DateFactory()
    text = _text(management_client, [date])

    assert management_client.delete(f"{TEXTS_URL}{text.pk}/").status_code == 204

    assert Date.objects.filter(pk=date.pk).exists()
    assert not date.probable_for_texts.exists()


def test_the_workspace_and_the_links_show_the_text_probable_dates_and_notes(management_client):
    ordered = _dates_out_of_label_and_id_order()
    text = _text(management_client, list(reversed(ordered)), "From the script.")
    link = cast(TextItemPart, TextItemPartFactory(text=text))
    expected = ([date.pk for date in ordered], "From the script.")

    workspace = management_client.get(
        f"/api/v1/manuscripts/management/historical-items/{link.item_part.historical_item_id}/"
    )
    listed = management_client.get(LINKS_URL, {"item_part": link.item_part_id})

    workspace_link = workspace.data["item_parts"][0]["texts"][0]
    listed_link = listed.data["results"][0]
    for row in (workspace_link, listed_link):
        assert (row["text_probable_dates"], row["text_dating_notes"]) == expected


def test_a_link_cannot_change_the_text_probable_dates(management_client):
    date = DateFactory()
    link = cast(TextItemPart, TextItemPartFactory())

    response = management_client.patch(
        f"{LINKS_URL}{link.pk}/", {"text_probable_dates": [date.pk], "text_dating_notes": "Changed."}, format="json"
    )

    assert response.status_code == 200
    assert (response.data["text_probable_dates"], response.data["text_dating_notes"]) == ([], "")


def test_the_public_part_lists_the_text_probable_date_labels_and_notes(management_client, api_client):
    ordered = _dates_out_of_label_and_id_order()
    text = _text(management_client, list(reversed(ordered)), "From the script.")
    link = cast(TextItemPart, TextItemPartFactory(text=text))
    plain = cast(TextItemPart, TextItemPartFactory(item_part=link.item_part))

    response = api_client.get(f"/api/v1/manuscripts/item-parts/{link.item_part_id}/")

    assert response.status_code == 200
    texts = {row["id"]: row["text"] for row in response.data["texts"]}
    assert (texts[link.pk]["probable_dates"], texts[link.pk]["dating_notes"]) == (
        [date.date for date in ordered],
        "From the script.",
    )
    assert (texts[plain.pk]["probable_dates"], texts[plain.pk]["dating_notes"]) == ([], "")


def _add_links_with_probable_dates(part: ItemPart):
    def add(count: int) -> None:
        for _ in range(count):
            text = cast(Text, TextFactory())
            text.probable_dates.set([DateFactory(), DateFactory()])
            TextItemPartFactory(item_part=part, text=text)

    return add


def _add_texts_with_probable_dates(count: int) -> None:
    for _ in range(count):
        cast(Text, TextFactory()).probable_dates.set([DateFactory(), DateFactory()])


def test_the_text_probable_dates_do_not_query_once_per_text(management_client, api_client):
    public_part = cast(ItemPart, ItemPartFactory())
    workspace_part = cast(ItemPart, ItemPartFactory())
    links_part = cast(ItemPart, ItemPartFactory())

    assert_query_count_constant(
        api_client, f"/api/v1/manuscripts/item-parts/{public_part.pk}/", _add_links_with_probable_dates(public_part)
    )
    assert_query_count_constant(
        management_client,
        f"/api/v1/manuscripts/management/historical-items/{workspace_part.historical_item_id}/",
        _add_links_with_probable_dates(workspace_part),
    )
    assert_query_count_constant(
        management_client, f"{LINKS_URL}?item_part={links_part.pk}", _add_links_with_probable_dates(links_part)
    )
    assert_query_count_constant(management_client, TEXTS_URL, _add_texts_with_probable_dates)
