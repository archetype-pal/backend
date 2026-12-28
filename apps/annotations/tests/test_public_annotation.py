"""A copy of linked text stored on a region stays out of every public answer."""

import json

import pytest
from rest_framework.test import APIClient

from apps.manuscripts.models import ImageText
from apps.manuscripts.tests.factories import ItemImageFactory, image_text, text_region
from apps.search.documents.clauses import build_clause_documents
from apps.search.documents.graphs import build_graph_document
from apps.search.documents.people import build_person_documents
from apps.search.documents.places import build_place_documents
from apps.search.documents.texts import build_text_document
from apps.users.tests.factories import SuperuserFactory, UserFactory

pytestmark = pytest.mark.django_db

SHAPE = {
    "type": "Feature",
    "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
    "properties": {
        "saved": 1,
        "elementid": {"refs": [{"text": "salutem", "type": "salutation"}]},
        "legacy_dpt_elementid": [["", "clause"], ["@text", "salutem"]],
    },
}
PUBLIC_SHAPE = {**SHAPE, "properties": {"saved": 1}}


@pytest.fixture
def region():
    return text_region(ItemImageFactory(), annotation=SHAPE)


def test_the_public_graph_routes_leave_the_copy_out(region):
    client = APIClient()

    [listed] = client.get(f"/api/v1/manuscripts/graphs/?item_image={region.item_image_id}").json()
    one = client.get(f"/api/v1/manuscripts/graphs/{region.id}/").json()

    assert listed["annotation"] == one["annotation"] == PUBLIC_SHAPE


def test_a_viewer_save_answers_without_the_copy_and_keeps_the_row(region):
    client = APIClient()
    client.force_authenticate(UserFactory())

    response = client.patch(f"/api/v1/annotations/graphs/{region.id}/", {"note": "seen"}, format="json")

    assert response.status_code == 200, response.data
    assert response.json()["annotation"] == PUBLIC_SHAPE
    region.refresh_from_db()
    assert region.annotation == SHAPE


def test_the_management_api_still_shows_what_is_stored(region):
    client = APIClient()
    client.force_authenticate(SuperuserFactory())

    response = client.get(f"/api/v1/management/annotations/graphs/{region.id}/")

    assert response.status_code == 200, response.data
    assert response.json()["annotation"] == SHAPE


def test_search_documents_leave_the_copy_out(region):
    link = f'corresp="#gid-{region.id}"'
    text = image_text(
        region.item_image,
        f'<p><seg type="address" {link}>Alpha</seg><persName type="name" {link}>John</persName>'
        f'<placeName type="region" {link}>Paris</placeName></p>',
        status=ImageText.Status.LIVE,
    )

    assert json.loads(build_graph_document(region)["coordinates"]) == PUBLIC_SHAPE
    documents = [
        build_text_document(text),
        *build_clause_documents(text),
        *build_person_documents(text),
        *build_place_documents(text),
    ]
    assert [json.loads(d["annotation_coordinates"]) for d in documents] == [PUBLIC_SHAPE] * 4


@pytest.mark.parametrize("annotation", [{"geometry": {}}, {"properties": None}, [], "x"])
def test_a_shape_without_a_copy_is_unchanged(annotation):
    assert text_region(ItemImageFactory(), annotation=annotation).public_annotation == annotation
