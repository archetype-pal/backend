import re
from typing import cast

from django.db import connection
from django.test.utils import CaptureQueriesContext
import pytest

from apps.common.models import Date
from apps.common.tests.factories import DateFactory
from apps.manuscripts.models import HistoricalItem, ItemPart
from apps.manuscripts.tests.factories import ItemPartFactory

pytestmark = pytest.mark.django_db

ITEMS_URL = "/api/v1/manuscripts/management/historical-items/"


def _date(label: str, low: int, high: int) -> Date:
    return cast(Date, DateFactory(date=label, min_weight=low, max_weight=high))


def _dates_out_of_label_and_id_order() -> list[Date]:
    late = _date("a 1200x1250", 1200, 1250)
    early = _date("b 1100x1150", 1100, 1150)
    shorter = _date("c 1100x1120", 1100, 1120)
    same_years = _date("0 1200x1250", 1200, 1250)
    return [shorter, early, same_years, late]


def _item(management_client, probable_dates: list[Date]) -> HistoricalItem:
    item: HistoricalItem = cast(ItemPart, ItemPartFactory()).historical_item
    response = management_client.patch(
        f"{ITEMS_URL}{item.pk}/", {"probable_dates": [date.pk for date in probable_dates]}, format="json"
    )
    assert response.status_code == 200, response.data
    return item


def _probable_dates(management_client, item: HistoricalItem) -> list[int]:
    return list(management_client.get(f"{ITEMS_URL}{item.pk}/").data["probable_dates"])


def test_an_item_is_created_with_probable_dates_listed_earliest_first(management_client):
    ordered = _dates_out_of_label_and_id_order()
    item_type = HistoricalItem._meta.get_field("type").choices[0][0]

    response = management_client.post(
        ITEMS_URL,
        {"type": item_type, "date": None, "probable_dates": [date.pk for date in reversed(ordered)]},
        format="json",
    )

    assert response.status_code == 201, response.data
    expected = [date.pk for date in ordered]
    assert response.data["probable_dates"] == expected
    assert _probable_dates(management_client, HistoricalItem.objects.get(pk=response.data["id"])) == expected


def test_an_update_replaces_the_list_and_leaving_it_out_keeps_it(management_client):
    first, second = DateFactory(), DateFactory()
    item = _item(management_client, [first, second])
    url = f"{ITEMS_URL}{item.pk}/"

    assert management_client.patch(url, {"probable_dates": [second.pk]}, format="json").status_code == 200
    assert _probable_dates(management_client, item) == [second.pk]

    assert management_client.patch(url, {"dating_notes": "Seen in 2024."}, format="json").status_code == 200
    assert _probable_dates(management_client, item) == [second.pk]

    assert management_client.patch(url, {"probable_dates": []}, format="json").status_code == 200
    assert _probable_dates(management_client, item) == []


def test_a_date_listed_twice_is_refused(management_client):
    item = _item(management_client, [])
    date = DateFactory()

    response = management_client.patch(f"{ITEMS_URL}{item.pk}/", {"probable_dates": [date.pk, date.pk]}, format="json")

    assert response.status_code == 400
    assert response.data == {"probable_dates": ["A probable date can be listed only once."]}
    assert _probable_dates(management_client, item) == []


def test_the_attributed_date_cannot_also_be_a_probable_date(management_client):
    other = DateFactory()
    item = _item(management_client, [other])
    url = f"{ITEMS_URL}{item.pk}/"

    listing_the_date = management_client.patch(url, {"probable_dates": [item.date_id]}, format="json")
    choosing_a_listed_date = management_client.patch(url, {"date": other.pk}, format="json")

    for response in (listing_the_date, choosing_a_listed_date):
        assert response.status_code == 400
        assert response.data["probable_dates"] == ["A probable date cannot be the attributed date."]
    item_date_id = item.date_id
    item.refresh_from_db()
    assert item.date_id == item_date_id
    assert _probable_dates(management_client, item) == [other.pk]


def test_the_attributed_date_cannot_be_listed_on_a_new_item(management_client):
    date = DateFactory()
    item_type = HistoricalItem._meta.get_field("type").choices[0][0]

    response = management_client.post(
        ITEMS_URL, {"type": item_type, "date": date.pk, "probable_dates": [date.pk]}, format="json"
    )

    assert response.status_code == 400
    assert not HistoricalItem.objects.exists()


def test_the_attributed_date_and_a_probable_date_can_swap_in_one_save(management_client):
    other = DateFactory()
    item = _item(management_client, [other])
    old_date_id = item.date_id

    response = management_client.patch(
        f"{ITEMS_URL}{item.pk}/", {"date": other.pk, "probable_dates": [old_date_id]}, format="json"
    )

    assert response.status_code == 200, response.data
    item.refresh_from_db()
    assert item.date_id == other.pk
    assert _probable_dates(management_client, item) == [old_date_id]


def test_a_date_that_is_a_probable_date_cannot_be_deleted(management_client):
    date = DateFactory()
    _item(management_client, [date])
    _item(management_client, [date])

    response = management_client.delete(f"/api/v1/management/common/dates/{date.pk}/")

    assert response.status_code == 409
    assert response.data["detail"] == "Cannot delete: still referenced by 2 item probable dates."
    assert Date.objects.filter(pk=date.pk).exists()


def test_the_public_manuscript_lists_probable_date_labels_earliest_first(management_client, api_client):
    ordered = _dates_out_of_label_and_id_order()
    item = _item(management_client, list(reversed(ordered)))
    part = item.itempart_set.get()
    blank_part = cast(ItemPart, ItemPartFactory())

    def public(part_id: int) -> list[str]:
        response = api_client.get(f"/api/v1/manuscripts/item-parts/{part_id}/")
        assert response.status_code == 200
        return list(response.data["historical_item"]["probable_dates"])

    assert public(part.pk) == [date.date for date in ordered]
    assert public(blank_part.pk) == []


def test_changing_the_date_does_not_load_the_old_date(management_client):
    item = _item(management_client, [])
    old = _date("1100x1150", 1100, 1150)
    HistoricalItem.objects.filter(pk=item.pk).update(date=old)
    new = _date("1200x1250", 1200, 1250)

    with CaptureQueriesContext(connection) as queries:
        response = management_client.patch(f"{ITEMS_URL}{item.pk}/", {"date": new.pk}, format="json")

    assert response.status_code == 200, response.data
    old_date_reads = [q["sql"] for q in queries if re.search(rf'"common_date"\."id" = {old.pk}\b', q["sql"])]
    assert old_date_reads == []
