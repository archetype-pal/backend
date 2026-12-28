"""The convert-on-read TEI download endpoint."""

import pytest

from apps.common.models import SiteLabel
from apps.common.tests.factories import PlaceFactory
from apps.manuscripts.models import ImageText
from apps.manuscripts.tests.factories import (
    LEGACY_DPT,
    CurrentItemFactory,
    ItemImageFactory,
    ItemPartFactory,
    RepositoryFactory,
    image_text,
)

pytestmark = pytest.mark.django_db


def _url(pk: int) -> str:
    return f"/api/v1/manuscripts/image-texts/{pk}/tei/"


def test_tei_download_returns_wrapped_document(api_client):
    text = image_text(ItemImageFactory(), LEGACY_DPT, status=ImageText.Status.LIVE)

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

    assert f"<publisher>{published_by}</publisher>" in body


def test_the_header_names_the_charter_and_its_page(api_client, settings):
    settings.FRONTEND_URL = "https://archetype.example/"
    place = PlaceFactory(name="Durham")
    repository = RepositoryFactory(name="Archives & Library", label="DCA", place=place)
    part = ItemPartFactory(current_item=CurrentItemFactory(repository=repository, shelfmark="Misc. Ch. 573"))
    image = ItemImageFactory(item_part=part, locus="face")
    text = image_text(image, "<p>x</p>", status=ImageText.Status.LIVE)

    body = api_client.get(_url(text.id)).content.decode()

    assert "<title>Transcription of DCA Misc. Ch. 573, face</title>" in body
    assert (
        "<msIdentifier><settlement>Durham</settlement><repository>Archives &amp; Library</repository>"
        '<idno type="shelfmark">Misc. Ch. 573</idno></msIdentifier>'
    ) in body
    assert f'<idno type="URI">https://archetype.example/manuscripts/{part.pk}/images/{image.pk}</idno>' in body


def test_a_text_on_no_physical_item_still_names_its_source(api_client):
    image = ItemImageFactory(item_part=ItemPartFactory(current_item=None, custom_label="Lost charter"), locus="")
    text = image_text(image, "<p>x</p>", status=ImageText.Status.LIVE)

    body = api_client.get(_url(text.id)).content.decode()

    assert f"<sourceDesc><p>Transcription of Lost charter, image {image.pk}</p></sourceDesc>" in body


@pytest.mark.parametrize(
    ("stored", "downloaded"),
    [
        # TEI names keep their capitals, which an HTML parser folds.
        ('<persName type="name">Dauid</persName>', '<persName type="name">Dauid</persName>'),
        ("<roleName>rex</roleName>", "<roleName>rex</roleName>"),
        # The line-end mark goes; one with a hyphen is inside a word.
        ('rex<lb source="ms">|</lb> Scott', 'rex<lb source="ms"/> Scott'),
        ('Sco<lb source="ms">-|</lb>ttorum', 'Sco<lb source="ms" break="no"/>ttorum'),
        # Any project's marks, or none.
        ("Sco<lb>⸗</lb>ttorum", 'Sco<lb break="no"/>ttorum'),
        ("rex<lb>¶ </lb>Scott", "rex<lb/>Scott"),
        ("Sco<lb>¬</lb>ttorum", 'Sco<lb break="no"/>ttorum'),
        ('Sco<lb break="no">-</lb>ttorum', 'Sco<lb break="no"/>ttorum'),
        ("rex<lb/>Scott", "rex<lb/>Scott"),
        # Typed right after the mark, in the editor.
        ('rex<lb source="ms">| et</lb>', 'rex<lb source="ms"/> et'),
        ("<lb>| ⁊</lb>", "<lb/> ⁊"),
        ("<lb>⁊ rex</lb>", "<lb/>⁊ rex"),
        ("<lb>| [et]</lb>", "<lb/> [et]"),
        # What legacy HTML left behind.
        ("a<br>b<br/>c", "a<lb/>b<lb/>c"),
        ("<em>struck through</em>", '<hi rend="italic">struck through</hi>'),
        ('Walt’<a href="#_ftn1" name="_ftnref1"></a> filio <abbr>Al</abbr>', "Walt’ filio <abbr>Al</abbr>"),
        ('<a class="x" href="https://a.test/?b=1&amp;c=2">x</a>', '<ref target="https://a.test/?b=1&amp;c=2">x</ref>'),
        ('<a href="https://a.test"/>one <a href="#f">1</a>', "one 1"),
        ('<p style="text-align: left" n="1"><span class="x">a</span></p>', '<p n="1">a</p>'),
    ],
)
def test_the_download_is_markup_that_tei_allows(api_client, stored, downloaded):
    text = image_text(ItemImageFactory(), stored, status=ImageText.Status.LIVE)

    assert f"<body>{downloaded}</body>" in api_client.get(_url(text.id)).content.decode()
    text.refresh_from_db()
    assert text.content == stored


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
