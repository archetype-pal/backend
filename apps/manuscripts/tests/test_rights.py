"""An image's copyright notice: its repository's by default, its own where set (#241)."""

import pytest

from apps.common.tests.query_counts import assert_query_count_constant
from apps.manuscripts.tests.factories import CurrentItemFactory, ItemImageFactory, ItemPartFactory, RepositoryFactory

IMAGES_URL = "/api/v1/manuscripts/item-images/"
MANAGEMENT_URL = "/api/v1/manuscripts/management/"
REPOSITORY_TERMS = "https://rightsstatements.org/vocab/InC-EDU/1.0/"
PUBLIC_DOMAIN = "https://creativecommons.org/publicdomain/mark/1.0/"


def _image(**fields):
    repository = RepositoryFactory(
        rights_statement=REPOSITORY_TERMS, attribution="© Example Archive", rights_notes="Emailed the archivist."
    )
    return ItemImageFactory(item_part=ItemPartFactory(current_item=CurrentItemFactory(repository=repository)), **fields)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({}, {"rights_statement": REPOSITORY_TERMS, "attribution": "© Example Archive"}),
        (
            {"attribution": "© The Photographer"},
            {"rights_statement": REPOSITORY_TERMS, "attribution": "© The Photographer"},
        ),
        (
            {"rights_statement": PUBLIC_DOMAIN},
            {"rights_statement": PUBLIC_DOMAIN, "attribution": "© Example Archive"},
        ),
    ],
)
def test_an_image_shows_its_repository_notice_unless_it_has_its_own(api_client, override, expected):
    image = _image(**override)

    response = api_client.get(f"{IMAGES_URL}{image.pk}/")

    assert response.data["rights"] == expected


@pytest.mark.django_db
def test_an_image_on_a_part_with_no_current_item_has_an_empty_notice(api_client):
    image = ItemImageFactory(item_part=ItemPartFactory(current_item=None))

    response = api_client.get(f"{IMAGES_URL}{image.pk}/")

    assert response.data["rights"] == {"rights_statement": "", "attribution": ""}


@pytest.mark.django_db
def test_the_image_list_reads_the_notice_without_a_query_per_image(api_client):
    assert_query_count_constant(api_client, IMAGES_URL, lambda count: [_image() for _ in range(count)])


@pytest.mark.django_db
def test_the_public_manuscript_never_shows_the_rights_notes(api_client):
    image = _image()

    part = api_client.get(f"/api/v1/manuscripts/item-parts/{image.item_part_id}/")
    public_image = api_client.get(f"{IMAGES_URL}{image.pk}/")

    assert "Emailed the archivist." not in part.content.decode() + public_image.content.decode()


@pytest.mark.django_db
def test_staff_set_the_notice_on_a_repository(management_client):
    repository = RepositoryFactory()
    notice = {"rights_statement": REPOSITORY_TERMS, "attribution": "© Example Archive", "rights_notes": "Asked 2026."}

    response = management_client.patch(f"{MANAGEMENT_URL}repositories/{repository.pk}/", data=notice, format="json")

    assert response.status_code == 200
    repository.refresh_from_db()
    assert {field: getattr(repository, field) for field in notice} == notice


@pytest.mark.django_db
def test_staff_override_the_notice_on_an_image_and_go_back_to_the_repository_one(management_client, api_client):
    image = _image()
    url = f"{MANAGEMENT_URL}item-images/{image.pk}/"

    management_client.patch(url, data={"attribution": "© The Photographer"}, format="json")
    assert api_client.get(f"{IMAGES_URL}{image.pk}/").data["rights"]["attribution"] == "© The Photographer"

    response = management_client.patch(url, data={"attribution": ""}, format="json")

    # The management row carries only the override, so the form can tell it from the inherited notice.
    assert response.data["attribution"] == ""
    assert api_client.get(f"{IMAGES_URL}{image.pk}/").data["rights"]["attribution"] == "© Example Archive"


@pytest.mark.django_db
def test_a_repository_takes_a_provider_notice_of_any_length(api_client, management_client):
    image = _image()
    notice = "© The British Library Board. " + "The image may be used for research. " * 12

    saved = management_client.patch(
        f"{MANAGEMENT_URL}repositories/{image.item_part.current_item.repository_id}/", {"attribution": notice.strip()}
    )

    assert saved.status_code == 200, saved.data
    assert api_client.get(f"{IMAGES_URL}{image.pk}/").data["rights"]["attribution"] == notice.strip()
