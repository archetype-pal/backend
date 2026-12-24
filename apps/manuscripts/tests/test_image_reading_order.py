"""Every page lists a part's images in one order: face, dorse, seals, then the rest."""

import pytest
from rest_framework.test import APIClient

from apps.manuscripts.models import HistoricalItem, ItemImage
from apps.manuscripts.services.historical_items import optimize_historical_item_management_queryset
from apps.manuscripts.tests.factories import ItemImageFactory, ItemPartFactory
from apps.search.registry import INDEX_REGISTRY
from apps.search.types import IndexType

READING_ORDER = ["face", "face: raking", "dorse", "dorse: raking", "Seal", "", "fol. 2r"]


@pytest.fixture
def part(db):
    part = ItemPartFactory()
    for locus in sorted(READING_ORDER, reverse=True):
        ItemImageFactory(item_part=part, locus=locus)
    return part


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


def test_search_card_shows_the_face(part):
    registration = INDEX_REGISTRY[IndexType.ITEM_PARTS]
    loaded = part._meta.model.objects.prefetch_related(*registration.prefetch_related).get(pk=part.pk)
    assert loaded.images.all()[0].locus == "face"
