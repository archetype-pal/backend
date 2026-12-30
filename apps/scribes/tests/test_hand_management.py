"""Management (backoffice) CRUD for Hand — archetype-pal/frontend#124."""

from typing import cast

import pytest

from apps.common.models import Date
from apps.common.tests.factories import DateFactory, PlaceFactory
from apps.common.tests.query_counts import assert_query_count_constant
from apps.manuscripts.tests.factories import (
    BibliographicSourceFactory,
    CurrentItemFactory,
    ItemPartFactory,
    RepositoryFactory,
    catalogued_item_part,
)
from apps.scribes.models import Hand, HandProbableDate
from apps.scribes.tests.factories import (
    HandDescriptionFactory,
    HandFactory,
    ScribeFactory,
    ScriptFactory,
    dates_with_labels_out_of_year_order,
)


@pytest.mark.django_db
class TestHandManagementViewSet:
    def _url(self, pk=None):
        base = "/api/v1/management/scribes/hands/"
        return f"{base}{pk}/" if pk else base

    def test_list_query_count_does_not_grow_with_rows(self, management_client):
        def add_hands(n: int) -> None:
            for i in range(n):
                part = ItemPartFactory() if i % 2 else catalogued_item_part()
                HandDescriptionFactory(hand=HandFactory(item_part=part))

        assert_query_count_constant(management_client, self._url(), add_hands)

    def test_description_is_not_required_on_create(self, management_client):
        scribe = ScribeFactory()
        item_part = ItemPartFactory()
        response = management_client.post(
            self._url(),
            data={"name": "New hand", "scribe": scribe.pk, "item_part": item_part.pk},
            format="json",
        )
        assert response.status_code == 201, response.json()
        assert response.json()["descriptions"] == []

    def test_descriptions_are_nested_read_only_with_source_label(self, management_client):
        source = BibliographicSourceFactory(label="BL")
        hand = HandFactory()
        HandDescriptionFactory(hand=hand, source=source, content="A round caroline hand.")
        HandDescriptionFactory(hand=hand, source=None, content="No known source for this one.")

        response = management_client.get(self._url(hand.pk))
        assert response.status_code == 200
        descriptions = response.json()["descriptions"]
        assert len(descriptions) == 2
        assert {"source_label": "BL", "content": "A round caroline hand."} in [
            {"source_label": d["source_label"], "content": d["content"]} for d in descriptions
        ]
        assert any(d["source_label"] is None for d in descriptions)

    def test_place_is_writable_by_id_and_exposes_a_display_name(self, management_client):
        hand = HandFactory(place=PlaceFactory(name="Canterbury"))
        response = management_client.get(self._url(hand.pk))
        assert response.status_code == 200
        assert response.json()["place"] == hand.place_id
        assert response.json()["place_display"] == "Canterbury"

        london = PlaceFactory(name="London")
        response = management_client.patch(self._url(hand.pk), data={"place": london.pk}, format="json")
        assert response.status_code == 200, response.json()
        hand.refresh_from_db()
        assert hand.place_id == london.pk

    def test_place_can_be_cleared_on_update(self, management_client):
        hand = HandFactory(place=PlaceFactory())
        response = management_client.patch(self._url(hand.pk), data={"place": None}, format="json")
        assert response.status_code == 200, response.json()
        hand.refresh_from_db()
        assert hand.place is None

    def test_backoffice_save_sets_and_clears_the_hand_images(self, management_client):
        """The hand page PATCHes its whole form; the ticked images are what persists."""
        from apps.manuscripts.tests.factories import ItemImageFactory

        hand = HandFactory()
        ticked, unticked = ItemImageFactory(item_part=hand.item_part), ItemImageFactory(item_part=hand.item_part)
        form = {"name": hand.name, "place": hand.place_id, "date": hand.date_id}

        response = management_client.patch(
            self._url(hand.pk), data={**form, "item_part_images": [ticked.pk]}, format="json"
        )
        assert response.status_code == 200, response.json()
        assert response.json()["item_part_images"] == [ticked.pk]
        assert list(hand.item_part_images.values_list("pk", flat=True)) == [ticked.pk]
        assert unticked.pk not in management_client.get(self._url(hand.pk)).json()["item_part_images"]

        response = management_client.patch(self._url(hand.pk), data={**form, "item_part_images": []}, format="json")
        assert response.status_code == 200, response.json()
        assert not hand.item_part_images.exists()

    def test_ticked_images_scope_the_public_hand_list(self, api_client):
        """What the image viewer asks for: only hands ticked on that image."""
        from apps.manuscripts.tests.factories import ItemImageFactory

        hand = HandFactory()
        HandFactory(item_part=hand.item_part)  # same part, not ticked on the image
        image = ItemImageFactory(item_part=hand.item_part)
        hand.item_part_images.add(image)

        response = api_client.get(f"/api/v1/hands/?item_part={hand.item_part_id}&item_part_images={image.pk}")
        assert response.status_code == 200
        assert [row["id"] for row in response.json()["results"]] == [hand.pk]

    @pytest.mark.parametrize("term", ["UniqueAlphaHand", "Aelfric", "Caroline", "Canterbury"])
    def test_list_searches_name_scribe_script_and_place(self, management_client, term):
        match = HandFactory(
            name="UniqueAlphaHand",
            scribe=ScribeFactory(name="Aelfric"),
            script=ScriptFactory(name="Caroline"),
            place=PlaceFactory(name="Canterbury"),
        )
        HandFactory(
            name="UniqueBetaHand",
            scribe=ScribeFactory(name="Byrhtferth"),
            script=ScriptFactory(name="Insular"),
            place=PlaceFactory(name="Bath"),
        )

        response = management_client.get(self._url(), {"search": term})

        assert [row["id"] for row in response.json()["results"]] == [match.id]

    @pytest.mark.parametrize("field", ["script", "date"])
    def test_list_filters_by_script_and_date(self, management_client, field):
        match = HandFactory()
        HandFactory()

        response = management_client.get(self._url(), {field: getattr(match, f"{field}_id")})

        assert [row["id"] for row in response.json()["results"]] == [match.id]

    def _hands_by_part(self):
        """Three hands in item-part order (the default), out of name and scribe-name order."""
        return [
            HandFactory(name=name, scribe=ScribeFactory(name=scribe), item_part=ItemPartFactory())
            for name, scribe in [("B hand", "Alpha"), ("A hand", "Gamma"), ("C hand", "Beta")]
        ]

    @pytest.mark.parametrize(
        ("ordering", "expected"),
        [
            ("name", ["A hand", "B hand", "C hand"]),
            ("scribe__name", ["B hand", "C hand", "A hand"]),
        ],
    )
    def test_list_sorts_by_the_chosen_field(self, management_client, ordering, expected):
        self._hands_by_part()

        response = management_client.get(self._url(), {"ordering": ordering})

        assert [row["name"] for row in response.json()["results"]] == expected

    @pytest.mark.parametrize(
        ("ordering", "dated_order"),
        [("date__min_weight,date__max_weight", [2, 1, 0]), ("-date__min_weight,-date__max_weight", [0, 1, 2])],
    )
    def test_list_sorts_by_date_years_with_undated_hands_last(self, management_client, ordering, dated_order):
        undated = HandFactory(date=None)
        dated = [
            HandFactory(date=DateFactory(min_weight=first, max_weight=last))
            for first, last in [(1100, 1150), (1100, 1120), (1050, 1250)]
        ]
        undated_too = HandFactory(date=None)

        response = management_client.get(self._url(), {"ordering": ordering})

        assert [row["id"] for row in response.json()["results"]] == [dated[i].id for i in dated_order] + [
            undated.id,
            undated_too.id,
        ]

    @pytest.mark.parametrize(
        ("ordering", "expected"),
        [("script__name", ["Caroline", "Minuscule", None]), ("-script__name", ["Minuscule", "Caroline", None])],
    )
    def test_list_sorts_by_script_name_with_hands_without_a_script_last(self, management_client, ordering, expected):
        HandFactory(script=None)
        HandFactory(script=ScriptFactory(name="Minuscule"))
        HandFactory(script=ScriptFactory(name="Caroline"))

        response = management_client.get(self._url(), {"ordering": ordering})

        assert [row["script_name"] for row in response.json()["results"]] == expected

    def test_list_sorts_by_the_item_part_it_shows(self, management_client):
        repository = RepositoryFactory(label="Repo")
        volume = CurrentItemFactory(repository=repository, shelfmark="MS 1")
        later = HandFactory(
            item_part=ItemPartFactory(
                current_item=CurrentItemFactory(repository=repository, shelfmark="MS 2"),
                current_item_locus="fols. 1 to 4",
            )
        )
        second = HandFactory(item_part=ItemPartFactory(current_item=volume, current_item_locus="fols. 9 to 12"))
        first = HandFactory(item_part=ItemPartFactory(current_item=volume, current_item_locus="fols. 1 to 8"))
        elsewhere = HandFactory(
            item_part=ItemPartFactory(
                current_item=CurrentItemFactory(repository=RepositoryFactory(label="Aberdeen"), shelfmark="MS 9")
            )
        )
        ordering = (
            "item_part__current_item__repository__label,"
            "item_part__current_item__shelfmark,"
            "item_part__current_item_locus"
        )

        response = management_client.get(self._url(), {"ordering": ordering})
        rows = response.json()["results"]

        assert [row["id"] for row in rows] == [elsewhere.id, first.id, second.id, later.id]
        assert rows[1]["item_part_display"] == "Repo MS 1 fols. 1 to 8"

    def test_unknown_ordering_is_ignored(self, management_client):
        self._hands_by_part()

        response = management_client.get(self._url(), {"ordering": "no_such_field"})

        assert response.status_code == 200
        assert [row["name"] for row in response.json()["results"]] == ["B hand", "A hand", "C hand"]

    def test_probable_dates_and_dating_notes_are_saved_and_listed_by_their_years(self, management_client):
        early, middle, late = dates_with_labels_out_of_year_order()

        response = management_client.post(
            self._url(),
            data={
                "name": "Dated hand",
                "scribe": ScribeFactory().pk,
                "item_part": ItemPartFactory().pk,
                "probable_dates": [late.pk, early.pk, middle.pk],
                "dating_notes": "Late eleventh century on the letter forms.",
            },
            format="json",
        )

        assert response.status_code == 201, response.json()
        assert response.json()["probable_dates"] == [early.pk, middle.pk, late.pk]
        detail = management_client.get(self._url(response.json()["id"])).json()
        assert (detail["probable_dates"], detail["dating_notes"]) == (
            [early.pk, middle.pk, late.pk],
            "Late eleventh century on the letter forms.",
        )

    def test_probable_dates_with_the_same_first_year_are_listed_by_their_last_year(self, management_client):
        wider = DateFactory(date="1100 x 1199", min_weight=1100, max_weight=1199)
        narrower = DateFactory(date="s. xii in.", min_weight=1100, max_weight=1130)
        hand = HandFactory()
        hand.probable_dates.add(wider, narrower)

        response = management_client.get(self._url(hand.pk))

        assert response.status_code == 200
        assert response.json()["probable_dates"] == [narrower.pk, wider.pk]

    def test_probable_dates_with_the_same_years_are_listed_by_their_label(self, management_client):
        later_label = DateFactory(date="s. xii med.", min_weight=1130, max_weight=1170)
        earlier_label = DateFactory(date="1130 x 1170", min_weight=1130, max_weight=1170)
        hand = HandFactory()
        hand.probable_dates.add(later_label, earlier_label)

        response = management_client.get(self._url(hand.pk))

        assert response.status_code == 200
        assert response.json()["probable_dates"] == [earlier_label.pk, later_label.pk]

    def test_a_write_without_probable_dates_keeps_them_and_an_empty_list_clears_them(self, management_client):
        hand = HandFactory()
        kept = DateFactory()
        hand.probable_dates.add(kept)

        renamed = management_client.patch(self._url(hand.pk), data={"name": "Renamed"}, format="json")
        assert renamed.status_code == 200, renamed.json()
        assert renamed.json()["probable_dates"] == [kept.pk]

        cleared = management_client.patch(self._url(hand.pk), data={"probable_dates": []}, format="json")
        assert cleared.status_code == 200, cleared.json()
        assert not hand.probable_dates.exists()

    def test_a_probable_date_is_listed_once_and_never_as_the_hand_date(self, management_client):
        hand = HandFactory()
        other = DateFactory()
        attributed_date_id = hand.date_id

        twice = management_client.patch(
            self._url(hand.pk), data={"probable_dates": [other.pk, other.pk]}, format="json"
        )
        assert twice.status_code == 400
        assert twice.json() == {"probable_dates": ["A probable date can be listed only once."]}

        as_date = management_client.patch(
            self._url(hand.pk), data={"probable_dates": [attributed_date_id]}, format="json"
        )
        assert as_date.status_code == 400
        assert as_date.json() == {"probable_dates": ["A probable date cannot be the attributed date."]}

        hand.probable_dates.add(other)
        onto_probable = management_client.patch(self._url(hand.pk), data={"date": other.pk}, format="json")
        assert onto_probable.status_code == 400
        assert onto_probable.json() == {"probable_dates": ["A probable date cannot be the attributed date."]}
        hand.refresh_from_db()
        assert (hand.date_id, list(hand.probable_dates.all())) == (attributed_date_id, [other])

    def test_a_date_that_is_still_a_probable_date_cannot_be_deleted(self, management_client):
        date = DateFactory()
        for hand in HandFactory.create_batch(2):
            hand.probable_dates.add(date)

        response = management_client.delete(f"/api/v1/management/common/dates/{date.pk}/")

        assert response.status_code == 409
        assert response.json()["detail"] == "Cannot delete: still referenced by 2 hand probable dates."
        assert Date.objects.filter(pk=date.pk).exists()

    def test_deleting_a_hand_drops_its_probable_date_links_and_keeps_the_dates(self, management_client):
        hand = HandFactory()
        date = DateFactory()
        hand.probable_dates.add(date)

        response = management_client.delete(self._url(hand.pk))

        assert response.status_code == 204
        assert not HandProbableDate.objects.filter(date=date).exists()
        assert Date.objects.filter(pk=date.pk).exists()

    def test_list_query_count_does_not_grow_with_probable_dates(self, management_client):
        def add_hands(n: int) -> None:
            for _ in range(n):
                cast(Hand, HandFactory()).probable_dates.add(*DateFactory.create_batch(2))

        assert_query_count_constant(management_client, self._url(), add_hands)

    def test_the_internal_note_is_saved_and_read_back(self, management_client):
        hand = HandFactory()

        response = management_client.patch(
            self._url(hand.pk), data={"internal_note": "Checked against the facsimile."}, format="json"
        )

        assert response.status_code == 200, response.json()
        assert management_client.get(self._url(hand.pk)).json()["internal_note"] == "Checked against the facsimile."
