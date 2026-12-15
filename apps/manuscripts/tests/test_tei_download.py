"""The convert-on-read TEI download endpoint."""

import pytest

from apps.common.models import SiteLabel
from apps.manuscripts.models import ImageText
from apps.manuscripts.tests.factories import LEGACY_DPT, ItemImageFactory, image_text

pytestmark = pytest.mark.django_db


def _url(pk: int) -> str:
    return f"/api/v1/manuscripts/image-texts/{pk}/tei/"


def test_tei_download_returns_wrapped_document(api_client):
    image = ItemImageFactory(locus="fol. 1r")
    text = image_text(image, LEGACY_DPT, status=ImageText.Status.LIVE)

    response = api_client.get(_url(text.id))

    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/tei+xml")
    assert response["Content-Disposition"] == f'attachment; filename="imagetext-{text.id}.tei"'
    body = response.content.decode()
    assert body.startswith('<?xml version="1.0"')
    assert "<TEI " in body and "<teiHeader>" in body
    # data-dpt converted to TEI; the link rides along as corresp.
    assert '<seg type="salutation" corresp="#gid-2824">salutem</seg>' in body
    assert "data-dpt" not in body
    assert "Transcription — fol. 1r" in body


@pytest.mark.parametrize(
    ("site_title", "published_by"),
    [
        ("Models of Authority", "Archetype — Models of Authority"),
        ("Hands & <Scripts>", "Archetype — Hands &amp; &lt;Scripts&gt;"),
        ("Archetype", "Archetype"),
    ],
)
def test_tei_download_names_the_site_it_came_from(api_client, site_title, published_by):
    SiteLabel.objects.update_or_create(key=SiteLabel.Key.SITE_TITLE, defaults={"value": {"en": site_title}})
    text = image_text(ItemImageFactory(), LEGACY_DPT, status=ImageText.Status.LIVE)

    body = api_client.get(_url(text.id)).content.decode()

    assert f"<publicationStmt><p>{published_by}</p></publicationStmt>" in body


def test_tei_download_hidden_from_anonymous_for_draft(api_client):
    image = ItemImageFactory()
    draft = image_text(image, LEGACY_DPT)

    assert api_client.get(_url(draft.id)).status_code == 404


def test_tei_download_visible_to_staff_for_draft(management_client):
    image = ItemImageFactory()
    draft = image_text(image, LEGACY_DPT)

    response = management_client.get(_url(draft.id))
    assert response.status_code == 200
    assert "<TEI " in response.content.decode()
