"""The import's placeholder part (pk -1) and its images are not served to the public."""

import pytest
from rest_framework.test import APIClient

from apps.manuscripts.tests.factories import ItemImageFactory, ItemPartFactory
from apps.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

PARTS = "/api/v1/manuscripts/item-parts/"
IMAGES = "/api/v1/manuscripts/item-images/"


@pytest.fixture
def orphan():
    part = ItemPartFactory(pk=-1, custom_label="Created for all the nulls")
    return ItemImageFactory(item_part=part, locus="http://db.poms.ac.uk/record/source/1714/#")


@pytest.fixture
def kept():
    return ItemImageFactory()


@pytest.fixture
def staff_client():
    client = APIClient()
    client.force_authenticate(user=UserFactory(is_staff=True))
    return client


def _ids(client, url, **params):
    return {row["id"] for row in client.get(url, params).data["results"]}


@pytest.mark.parametrize("client", ["api_client", "authenticated_client"])
def test_readers_do_not_get_it(request, client, orphan, kept):
    client = request.getfixturevalue(client)

    assert _ids(client, PARTS) == {kept.item_part_id}
    assert _ids(client, IMAGES) == {kept.id}
    assert _ids(client, IMAGES, item_part=-1) == set()
    for url in (f"{PARTS}-1/", f"{PARTS}-1/tei/", f"{IMAGES}{orphan.id}/"):
        assert client.get(url).status_code == 404
    assert client.get(f"{PARTS}{kept.item_part_id}/").status_code == 200
    assert client.get(f"{IMAGES}{kept.id}/").status_code == 200


@pytest.mark.parametrize("client", ["staff_client", "management_client"])
def test_staff_still_do(request, client, orphan, kept):
    client = request.getfixturevalue(client)

    assert _ids(client, PARTS) == {-1, kept.item_part_id}
    assert _ids(client, IMAGES, item_part=-1) == {orphan.id}
    assert client.get(f"{PARTS}-1/").status_code == 200
    assert client.get(f"{IMAGES}{orphan.id}/").status_code == 200


def test_the_backoffice_still_lists_it_with_its_images(management_client, orphan):
    parts = management_client.get("/api/v1/manuscripts/management/item-parts/").json()["results"]
    images = management_client.get("/api/v1/manuscripts/management/item-images/", {"item_part": -1}).json()["results"]

    assert [row["id"] for row in parts] == [-1]
    assert [row["id"] for row in images] == [orphan.id]
