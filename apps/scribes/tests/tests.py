"""Public scribes and hands endpoints."""

from typing import cast

import pytest

from apps.annotations.tests.factories import GraphFactory
from apps.common.services.site_features import update_site_features
from apps.common.tests.factories import DateFactory, PlaceFactory
from apps.common.tests.query_counts import assert_query_count_constant
from apps.manuscripts.tests.factories import BibliographicSourceFactory, ItemPartFactory
from apps.scribes.models import Hand, Scribe
from apps.scribes.tests.factories import (
    HandDescriptionFactory,
    HandFactory,
    ScribeFactory,
    ScriptFactory,
    dates_with_labels_out_of_year_order,
)

pytestmark = pytest.mark.django_db


def test_scribe_detail_shows_its_period_as_text(api_client):
    scribe = ScribeFactory()

    response = api_client.get(f"/api/v1/scribes/{scribe.id}/")

    assert response.status_code == 200
    assert (response.data["id"], response.data["name"], response.data["period"]) == (
        scribe.id,
        scribe.name,
        scribe.period.date,
    )


def test_scribe_and_hand_details_name_the_scriptorium(api_client):
    hand = HandFactory(scribe=ScribeFactory(scriptorium=PlaceFactory(name="Canterbury")))
    unplaced = ScribeFactory(scriptorium=None)

    assert api_client.get(f"/api/v1/scribes/{hand.scribe_id}/").data["scriptorium"] == "Canterbury"
    assert api_client.get(f"/api/v1/hands/{hand.id}/").data["scriptorium"] == "Canterbury"
    assert api_client.get(f"/api/v1/scribes/{unplaced.id}/").data["scriptorium"] == ""


def test_scribe_list_query_count_does_not_grow_with_rows(api_client):
    def add_scribes(n: int) -> None:
        for i in range(n):
            # Each row lists the scribe's idiographs; a scribe may have none yet.
            if i % 2:
                ScribeFactory()
            else:
                GraphFactory(hand=HandFactory(scribe=ScribeFactory()))

    assert_query_count_constant(api_client, "/api/v1/scribes/", add_scribes)


def test_hand_detail_shows_labels_not_ids(api_client):
    hand = HandFactory()
    HandDescriptionFactory(hand=hand, source=BibliographicSourceFactory(label="BL"), content="A round caroline hand.")
    HandDescriptionFactory(hand=hand, source=None, content="No known source.")

    response = api_client.get(f"/api/v1/hands/{hand.id}/")

    assert response.status_code == 200
    assert response.data["name"] == hand.name
    assert (response.data["place"], response.data["date"]) == (hand.place.name, hand.date.date)
    assert sorted((d["source_label"] or "", d["content"]) for d in response.data["descriptions"]) == [
        ("", "No known source."),
        ("BL", "A round caroline hand."),
    ]


def test_hand_shows_its_script_name_or_null(api_client):
    scribe = ScribeFactory()
    with_script = HandFactory(scribe=scribe, script=ScriptFactory(name="Caroline minuscule"))
    without_script = HandFactory(scribe=scribe, script=None)

    assert api_client.get(f"/api/v1/hands/{with_script.id}/").data["script"] == "Caroline minuscule"
    assert api_client.get(f"/api/v1/hands/{without_script.id}/").data["script"] is None
    listed = api_client.get(f"/api/v1/hands/?scribe={scribe.id}").data["results"]
    assert {hand["id"]: hand["script"] for hand in listed} == {
        with_script.id: "Caroline minuscule",
        without_script.id: None,
    }


def test_hand_list_query_count_does_not_grow_with_hands(api_client):
    assert_query_count_constant(api_client, "/api/v1/hands/", HandFactory.create_batch)


def test_hand_list_follows_the_display_order(api_client):
    item_part = ItemPartFactory()
    third = HandFactory(item_part=item_part, name="A", display_order=3)
    first = HandFactory(item_part=item_part, name="B", display_order=1)
    second = HandFactory(item_part=item_part, name="C", display_order=2)

    response = api_client.get(f"/api/v1/hands/?item_part={item_part.id}")

    assert [row["id"] for row in response.data["results"]] == [first.id, second.id, third.id]
    assert [row["display_order"] for row in response.data["results"]] == [1, 2, 3]


def test_hand_list_labels_the_manuscript_each_hand_sits_on(api_client):
    # The Scribe page labels each hand's manuscript with this (frontend#144).
    item_part = ItemPartFactory(current_item_locus="f. 1r")
    hand = HandFactory(item_part=item_part)

    response = api_client.get(f"/api/v1/hands/?scribe={hand.scribe_id}")

    current_item = item_part.current_item
    assert response.data["results"][0]["item_part_display_label"] == (
        f"{current_item.repository.label} {current_item.shelfmark} f. 1r"
    )


@pytest.mark.parametrize("switch", [None, False])
def test_hand_and_scribe_dating_stays_out_of_the_public_api_unless_the_switch_is_on(api_client, switch):
    if switch is not None:
        update_site_features({"features": {"handScribeDating": switch}})
    hand = HandFactory(dating_notes="Evidence that was never public.")
    hand.probable_dates.add(DateFactory())
    hand.scribe.dating_notes = "Scribe evidence that was never public."
    hand.scribe.save()
    hand.scribe.probable_dates.add(DateFactory())

    for url in (
        f"/api/v1/hands/{hand.id}/",
        f"/api/v1/hands/?scribe={hand.scribe_id}",
        f"/api/v1/scribes/{hand.scribe_id}/",
        "/api/v1/scribes/",
    ):
        response = api_client.get(url)
        assert response.status_code == 200
        assert b"probable_dates" not in response.content
        assert b"dating_notes" not in response.content
        assert b"never public" not in response.content


def test_the_switch_shows_probable_dates_by_their_years_and_dating_notes(api_client):
    update_site_features({"features": {"handScribeDating": True}})
    early, middle, late = dates_with_labels_out_of_year_order()
    hand = HandFactory(dating_notes="Late eleventh century on the letter forms.")
    hand.probable_dates.add(late, early, middle)
    scribe = hand.scribe
    scribe.dating_notes = "Witnessed charters in the 1150s."
    scribe.save()
    scribe.probable_dates.add(late, middle)

    hand_data = api_client.get(f"/api/v1/hands/{hand.id}/").data
    listed = api_client.get(f"/api/v1/hands/?scribe={scribe.id}").data["results"]
    scribe_data = api_client.get(f"/api/v1/scribes/{scribe.id}/").data

    assert (hand_data["probable_dates"], hand_data["dating_notes"]) == (
        ["s. xi", "s. xi ex.", "1150 x 1160"],
        "Late eleventh century on the letter forms.",
    )
    assert [row["probable_dates"] for row in listed] == [["s. xi", "s. xi ex.", "1150 x 1160"]]
    assert (scribe_data["probable_dates"], scribe_data["dating_notes"]) == (
        ["s. xi ex.", "1150 x 1160"],
        "Witnessed charters in the 1150s.",
    )


def test_hand_list_query_count_does_not_grow_with_shown_probable_dates(api_client):
    update_site_features({"features": {"handScribeDating": True}})

    def add_hands(n: int) -> None:
        for _ in range(n):
            cast(Hand, HandFactory()).probable_dates.add(*DateFactory.create_batch(2))

    assert_query_count_constant(api_client, "/api/v1/hands/", add_hands)


def test_scribe_list_query_count_does_not_grow_with_shown_probable_dates(api_client):
    update_site_features({"features": {"handScribeDating": True}})

    def add_scribes(n: int) -> None:
        for _ in range(n):
            cast(Scribe, ScribeFactory()).probable_dates.add(*DateFactory.create_batch(2))

    assert_query_count_constant(api_client, "/api/v1/scribes/", add_scribes)


def test_the_internal_note_never_reaches_the_public_hand_api(api_client):
    update_site_features({"features": {"handScribeDating": True}})
    hand = HandFactory(internal_note="Staff only remark.")

    for url in (f"/api/v1/hands/{hand.id}/", f"/api/v1/hands/?scribe={hand.scribe_id}"):
        response = api_client.get(url)
        assert response.status_code == 200
        assert b"internal_note" not in response.content
        assert b"Staff only remark." not in response.content
