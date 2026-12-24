"""Every page lists a part's images in one order: the numbers its editors gave, then the rest by locus."""

import pytest
from rest_framework.test import APIClient

from apps.manuscripts.models import HistoricalItem, ItemImage
from apps.manuscripts.services.historical_items import optimize_historical_item_management_queryset
from apps.manuscripts.tests.factories import ItemImageFactory, ItemPartFactory
from apps.search.registry import INDEX_REGISTRY
from apps.search.types import IndexType

READING_ORDER = ["title page", "plate", "", "3r", "4v"]


@pytest.fixture
def part(db):
    part = ItemPartFactory()
    for locus, sequence in (("4v", None), ("plate", 2), ("3r", None), ("title page", 1), ("", None)):
        ItemImageFactory(item_part=part, locus=locus, sequence=sequence)
    return part


def test_without_any_number_the_order_is_by_locus(db):
    part = ItemPartFactory()
    for locus in ("b", "c", "a"):
        ItemImageFactory(item_part=part, locus=locus)
    assert [image.locus for image in ItemImage.objects.filter(item_part=part).in_reading_order()] == ["a", "b", "c"]


def test_an_editor_sets_and_clears_the_number(part, management_client):
    image = part.images.get(locus="4v")
    url = f"/api/v1/manuscripts/management/item-images/{image.pk}/"

    assert management_client.patch(url, {"sequence": 7}, format="json").data["sequence"] == 7
    assert management_client.patch(url, {"sequence": None}, format="json").data["sequence"] is None
    assert management_client.patch(url, {"sequence": -1}, format="json").status_code == 400


def test_an_image_that_moves_loses_its_number(part, management_client):
    image = part.images.get(locus="plate")
    url = f"/api/v1/manuscripts/management/item-images/{image.pk}/"

    assert management_client.patch(url, {"item_part": ItemPartFactory().pk}, format="json").data["sequence"] is None
    moved = {"item_part": part.pk, "sequence": 3}
    assert management_client.patch(url, moved, format="json").data["sequence"] == 3


def test_public_api(part):
    response = APIClient().get("/api/v1/manuscripts/item-images/", {"item_part": part.id})
    assert [image["locus"] for image in response.data["results"]] == READING_ORDER


def test_backoffice_images(part, management_client):
    response = management_client.get("/api/v1/manuscripts/management/item-images/", {"item_part": part.id})
    assert [image["locus"] for image in response.data["results"]] == READING_ORDER


def test_manifest(part):
    manifest = APIClient().get(f"/api/v1/iiif/item-parts/{part.id}/manifest").json()
    unnamed = f"Image {ItemImage.objects.get(locus='').id}"
    assert [canvas["label"]["none"][0] for canvas in manifest["items"]] == [locus or unnamed for locus in READING_ORDER]


def test_backoffice_manuscript(part):
    queryset = optimize_historical_item_management_queryset(HistoricalItem.objects.all(), action="retrieve")
    [loaded] = queryset.get(pk=part.historical_item_id).itempart_set.all()
    assert [image.locus for image in loaded.images.all()] == READING_ORDER


def test_search_card_shows_the_first_image(part):
    registration = INDEX_REGISTRY[IndexType.ITEM_PARTS]
    loaded = part._meta.model.objects.prefetch_related(*registration.prefetch_related).get(pk=part.pk)
    assert loaded.images.all()[0].locus == "title page"
