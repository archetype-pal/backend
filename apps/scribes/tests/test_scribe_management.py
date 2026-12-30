"""Management (backoffice) list behaviour for Scribe."""

from typing import cast

import pytest

from apps.common.models import Date
from apps.common.tests.factories import DateFactory, PlaceFactory
from apps.common.tests.query_counts import assert_query_count_constant
from apps.scribes.models import Scribe
from apps.scribes.tests.factories import HandFactory, ScribeFactory, dates_with_labels_out_of_year_order


@pytest.mark.django_db
class TestScribeManagementViewSet:
    url = "/api/v1/management/scribes/scribes/"

    def test_list_searches_name_and_scriptorium(self, management_client):
        ScribeFactory(name="UniqueScribeX", scriptorium=PlaceFactory(name="Glasgow"))
        ScribeFactory(name="UniqueScribeY", scriptorium=PlaceFactory(name="Edinburgh"))

        by_name = management_client.get(self.url, {"search": "UniqueScribeX"})
        assert [row["name"] for row in by_name.json()["results"]] == ["UniqueScribeX"]

        by_scriptorium = management_client.get(self.url, {"search": "Edinburgh"})
        assert [row["name"] for row in by_scriptorium.json()["results"]] == ["UniqueScribeY"]

    def test_a_scribe_takes_its_scriptorium_from_the_place_list(self, management_client):
        scribe = ScribeFactory(scriptorium=None)
        place = PlaceFactory(name="Worcester")

        response = management_client.patch(f"{self.url}{scribe.id}/", {"scriptorium": place.id}, format="json")

        assert response.status_code == 200
        assert (response.data["scriptorium"], response.data["scriptorium_display"]) == (place.id, "Worcester")

    def test_list_query_count_does_not_grow_with_rows(self, management_client):
        assert_query_count_constant(management_client, self.url, ScribeFactory.create_batch)

    def test_list_filters_by_period(self, management_client):
        match = ScribeFactory()
        ScribeFactory()

        response = management_client.get(self.url, {"period": match.period_id})

        assert [row["id"] for row in response.json()["results"]] == [match.id]

    def test_ordering_by_hand_count(self, management_client):
        quiet = ScribeFactory(name="OrderingScribe")
        busy = ScribeFactory(name="OrderingScribe")
        HandFactory.create_batch(2, scribe=busy)

        by_hands = management_client.get(self.url, {"ordering": "-hand_count"})
        assert [(row["id"], row["hand_count"]) for row in by_hands.json()["results"]] == [(busy.id, 2), (quiet.id, 0)]

    @pytest.mark.parametrize(
        ("ordering", "dated_order"),
        [("period__min_weight,period__max_weight", [2, 1, 0]), ("-period__min_weight,-period__max_weight", [0, 1, 2])],
    )
    def test_ordering_by_period_years_with_undated_scribes_last(self, management_client, ordering, dated_order):
        undated = ScribeFactory(name="Scribe 0", period=None)
        dated = [
            ScribeFactory(name=f"Scribe {i}", period=DateFactory(min_weight=first, max_weight=last))
            for i, (first, last) in enumerate([(1100, 1150), (1100, 1120), (1050, 1250)], start=1)
        ]

        response = management_client.get(self.url, {"ordering": ordering})

        assert [row["id"] for row in response.json()["results"]] == [dated[i].id for i in dated_order] + [undated.id]

    @pytest.mark.parametrize(
        ("ordering", "expected"),
        [("scriptorium__name", ["Durham", "York", None]), ("-scriptorium__name", ["York", "Durham", None])],
    )
    def test_ordering_by_scriptorium_name_with_scribes_without_one_last(self, management_client, ordering, expected):
        ScribeFactory(name="Scribe 0", scriptorium=None)
        ScribeFactory(name="Scribe 1", scriptorium=PlaceFactory(name="York"))
        ScribeFactory(name="Scribe 2", scriptorium=PlaceFactory(name="Durham"))

        response = management_client.get(self.url, {"ordering": ordering})

        assert [row["scriptorium_display"] for row in response.json()["results"]] == expected

    def test_create_returns_zero_hand_count(self, management_client):
        response = management_client.post(self.url, {"name": "Fresh scribe"}, format="json")
        assert response.status_code == 201
        assert response.json()["hand_count"] == 0

    def test_probable_dates_and_dating_notes_are_saved_and_listed_by_their_years(self, management_client):
        scribe = ScribeFactory()
        early, middle, late = dates_with_labels_out_of_year_order()

        response = management_client.patch(
            f"{self.url}{scribe.id}/",
            {"probable_dates": [late.pk, early.pk, middle.pk], "dating_notes": "Witnessed charters in the 1150s."},
            format="json",
        )

        assert response.status_code == 200, response.json()
        assert response.json()["probable_dates"] == [early.pk, middle.pk, late.pk]
        detail = management_client.get(f"{self.url}{scribe.id}/").json()
        assert (detail["probable_dates"], detail["dating_notes"]) == (
            [early.pk, middle.pk, late.pk],
            "Witnessed charters in the 1150s.",
        )

    def test_a_probable_date_is_listed_once_and_never_as_the_period(self, management_client):
        scribe = ScribeFactory()
        other = DateFactory()

        twice = management_client.patch(
            f"{self.url}{scribe.id}/", {"probable_dates": [other.pk, other.pk]}, format="json"
        )
        assert twice.status_code == 400
        assert twice.json() == {"probable_dates": ["A probable date can be listed only once."]}

        as_period = management_client.patch(
            f"{self.url}{scribe.id}/", {"probable_dates": [scribe.period_id]}, format="json"
        )
        assert as_period.status_code == 400
        assert as_period.json() == {"probable_dates": ["A probable date cannot be the attributed date."]}
        assert not scribe.probable_dates.exists()

    def test_a_date_that_is_still_a_probable_date_cannot_be_deleted(self, management_client):
        date = DateFactory()
        ScribeFactory().probable_dates.add(date)

        response = management_client.delete(f"/api/v1/management/common/dates/{date.pk}/")

        assert response.status_code == 409
        assert response.json()["detail"] == "Cannot delete: still referenced by 1 scribe probable date."
        assert Date.objects.filter(pk=date.pk).exists()

    def test_list_query_count_does_not_grow_with_probable_dates(self, management_client):
        def add_scribes(n: int) -> None:
            for _ in range(n):
                cast(Scribe, ScribeFactory()).probable_dates.add(*DateFactory.create_batch(2))

        assert_query_count_constant(management_client, self.url, add_scribes)
