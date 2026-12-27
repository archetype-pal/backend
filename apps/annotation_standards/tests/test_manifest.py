"""IIIF Presentation 3.0 manifest builder and endpoint."""

import pytest

from apps.annotation_standards.manifest import _licence_uri, build_manifest
from apps.annotations.models import Graph
from apps.common.tests.query_counts import assert_query_count_constant
from apps.manuscripts.models import ImageText
from apps.manuscripts.tests.factories import ItemImageFactory, image_text, text_region
from apps.scribes.tests.factories import HandFactory
from apps.symbols_structure.tests.factories import AllographFactory, CharacterFactory

pytestmark = pytest.mark.django_db

POLY = {
    "type": "Feature",
    "geometry": {"type": "Polygon", "coordinates": [[[10, 20], [110, 20], [110, 70], [10, 70], [10, 20]]]},
}


def _stub_dims(_identifier):
    return (4000, 6000)


def test_manifest_structure_with_transcription():
    image = ItemImageFactory(locus="fol. 1r")
    graph = text_region(image, annotation=POLY)
    text = image_text(
        image, f'<p><seg type="address" corresp="#gid-{graph.id}">Omnibus</seg></p>', status=ImageText.Status.LIVE
    )
    manifest = build_manifest(
        image.item_part,
        images=[image],
        texts_by_image={image.id: [text]},
        graph_lookup={graph.id: graph},
        base_url="http://x",
        dims=_stub_dims,
    )

    assert manifest["type"] == "Manifest"
    assert manifest["@context"] == "http://iiif.io/api/presentation/3/context.json"
    canvas = manifest["items"][0]
    assert canvas["type"] == "Canvas"
    assert (canvas["width"], canvas["height"]) == (4000, 6000)
    # painting annotation present
    painting = canvas["items"][0]["items"][0]
    assert painting["motivation"] == "painting"
    assert painting["body"]["type"] == "Image"
    # No tile `service`: SIPI's non-power-of-two scaleFactors break OpenSeadragon's
    # tile-pyramid math (see the comment in manifest.py's `_canvas`).
    assert "service" not in painting["body"]
    # transcription supplement anchored to a region, Y-flipped to IIIF origin
    supplement = canvas["annotations"][0]["items"][0]
    assert supplement["motivation"] == "supplementing"
    assert supplement["body"]["value"] == "Omnibus"
    # legacy y=20..70 on a 6000px image → flipped top = 6000-70 = 5930, h=50
    assert supplement["target"] == f"{canvas['id']}#xywh=10,5930,100,50"


def test_manifest_omits_empty_language():
    image = ItemImageFactory()
    graph = text_region(image, annotation=POLY)
    text = image_text(
        image, f'<p><seg corresp="#gid-{graph.id}">x</seg></p>', status=ImageText.Status.LIVE, language=""
    )
    manifest = build_manifest(
        image.item_part,
        images=[image],
        texts_by_image={image.id: [text]},
        graph_lookup={graph.id: graph},
        base_url="http://x",
        dims=_stub_dims,
    )
    body = manifest["items"][0]["annotations"][0]["items"][0]["body"]
    assert "language" not in body  # never emit `"language": null`


def test_manifest_without_text_has_no_supplement():
    image = ItemImageFactory()
    manifest = build_manifest(
        image.item_part,
        images=[image],
        texts_by_image={},
        graph_lookup={},
        base_url="http://x",
        dims=_stub_dims,
    )
    canvas = manifest["items"][0]
    assert "annotations" not in canvas


def test_manifest_includes_image_type_graph_as_describing_annotation():
    image = ItemImageFactory()
    allograph = AllographFactory(name="Caroline a", character=CharacterFactory(name="a"))
    graph = Graph.objects.create(
        item_image=image,
        annotation=POLY,
        annotation_type="image",
        note="a well-formed ampersand",
        allograph=allograph,
        hand=HandFactory(),
    )
    manifest = build_manifest(
        image.item_part,
        images=[image],
        texts_by_image={},
        graph_lookup={},
        graphs_by_image={image.id: [graph]},
        base_url="http://x",
        dims=_stub_dims,
    )
    canvas = manifest["items"][0]
    graph_page = canvas["annotations"][0]
    annotation = graph_page["items"][0]
    assert annotation["motivation"] == "describing"
    assert annotation["target"] == f"{canvas['id']}#xywh=10,5930,100,50"
    # note (commenting) + allograph/character label + allograph link (manifest annotations
    # don't carry the creation date — that's graph_to_w3c-only, see annotation_body_items)
    assert annotation["body"] == [
        {"type": "TextualBody", "value": "a well-formed ampersand", "purpose": "commenting"},
        {"type": "TextualBody", "value": "Caroline a (a)", "purpose": "classifying"},
        {
            "type": "SpecificResource",
            "source": f"http://x/api/v1/symbols_structure/allographs/{graph.allograph_id}/",
            "purpose": "classifying",
        },
    ]


def test_manifest_includes_editorial_graph_as_commenting_annotation():
    image = ItemImageFactory()
    graph = Graph.objects.create(item_image=image, annotation=POLY, annotation_type="editorial", note="illegible")
    manifest = build_manifest(
        image.item_part,
        images=[image],
        texts_by_image={},
        graph_lookup={},
        graphs_by_image={image.id: [graph]},
        base_url="http://x",
        dims=_stub_dims,
    )
    graph_page = manifest["items"][0]["annotations"][0]
    assert graph_page["items"][0]["motivation"] == "commenting"


def test_manifest_excludes_text_type_graphs_from_the_graph_annotation_page():
    """TEXT-typed Graphs are already surfaced via the transcription supplement
    (when TEI-referenced); including them again here would duplicate them."""
    image = ItemImageFactory()
    graph = text_region(image, annotation=POLY)
    manifest = build_manifest(
        image.item_part,
        images=[image],
        texts_by_image={},
        graph_lookup={},
        graphs_by_image={image.id: [graph]},
        base_url="http://x",
        dims=_stub_dims,
    )
    canvas = manifest["items"][0]
    assert "annotations" not in canvas


def test_manifest_endpoint_includes_image_type_graphs(api_client):
    image = ItemImageFactory()
    Graph.objects.create(
        item_image=image,
        annotation=POLY,
        annotation_type="image",
        note="a mark",
        allograph=AllographFactory(),
        hand=HandFactory(),
    )
    res = api_client.get(f"/api/v1/iiif/item-parts/{image.item_part_id}/manifest")
    assert res.status_code == 200
    canvas = res.data["items"][0]
    assert any(page["id"].endswith("/graphs") for page in canvas["annotations"])


def test_manifest_endpoint_shows_editorial_graphs_to_signed_in_users_only(api_client, authenticated_client):
    image = ItemImageFactory()
    Graph.objects.create(item_image=image, annotation=POLY, annotation_type="editorial", note="illegible")
    url = f"/api/v1/iiif/item-parts/{image.item_part_id}/manifest"

    res = api_client.get(url)
    assert res.status_code == 200
    assert "annotations" not in res.data["items"][0]
    assert "illegible" not in res.content.decode()

    res = authenticated_client.get(url)
    assert res.status_code == 200
    graph_page = res.data["items"][0]["annotations"][0]
    assert [item["motivation"] for item in graph_page["items"]] == ["commenting"]
    assert "illegible" in res.content.decode()


CC_BY = "https://creativecommons.org/licenses/by/4.0/"
CC_BY_URI = "http://creativecommons.org/licenses/by/4.0/"


def _manifest_of(*images):
    return build_manifest(images[0].item_part, images=list(images), texts_by_image={}, graph_lookup={}, dims=_stub_dims)


def test_manifest_without_a_notice_has_no_rights():
    manifest = _manifest_of(ItemImageFactory())

    assert not {"rights", "requiredStatement"} & (manifest.keys() | manifest["items"][0].keys())


def test_manifest_carries_the_repository_notice_and_licence():
    image = ItemImageFactory()
    repository = image.item_part.current_item.repository
    repository.attribution, repository.rights_statement = "© The Library", CC_BY

    manifest = _manifest_of(image)

    assert manifest["requiredStatement"]["value"] == {"none": [f"© The Library {CC_BY}"]}
    assert manifest["rights"] == CC_BY_URI
    assert "requiredStatement" not in manifest["items"][0]


def test_a_rights_page_that_is_no_licence_only_appears_in_the_notice():
    image = ItemImageFactory()
    image.item_part.current_item.repository.rights_statement = "https://library.example.org/terms"

    manifest = _manifest_of(image)

    assert manifest["requiredStatement"]["value"] == {"none": ["https://library.example.org/terms"]}
    assert "rights" not in manifest


def test_an_image_with_its_own_notice_states_it_on_its_canvas():
    image = ItemImageFactory(attribution="© A photographer")
    image.item_part.current_item.repository.rights_statement = CC_BY

    canvas = _manifest_of(image)["items"][0]

    assert canvas["requiredStatement"]["value"] == {"none": [f"© A photographer {CC_BY}"]}
    assert canvas["rights"] == CC_BY_URI


def _manifest_with(*rights_statements):
    images = [ItemImageFactory(rights_statement=rights_statements[0])]
    part = images[0].item_part
    part.current_item.repository.rights_statement = CC_BY
    images += [ItemImageFactory(item_part=part, rights_statement=statement) for statement in rights_statements[1:]]
    return build_manifest(part, images=images, texts_by_image={}, graph_lookup={}, dims=lambda _: (100, 100))


def test_a_licence_that_one_image_does_not_share_is_stated_by_the_others():
    """A program that reads only the manifest's `rights` would apply it to that image too."""
    manifest = _manifest_with("https://archive.example.org/terms", "")

    assert "rights" not in manifest
    assert manifest["requiredStatement"]["value"] == {"none": [CC_BY]}
    other, sharing = manifest["items"]
    assert "rights" not in other
    assert other["requiredStatement"]["value"] == {"none": ["https://archive.example.org/terms"]}
    assert sharing["rights"] == CC_BY_URI


def test_the_same_licence_written_another_way_is_still_shared():
    assert _manifest_with(f"{CC_BY}deed.en", "")["rights"] == CC_BY_URI


def test_manifest_of_a_part_without_a_current_item():
    image = ItemImageFactory(item_part__current_item=None)

    assert "requiredStatement" not in _manifest_of(image)


@pytest.mark.parametrize(
    ("address", "uri"),
    [
        (CC_BY, CC_BY_URI),
        ("https://www.creativecommons.org/licenses/by/4.0", CC_BY_URI),
        ("https://creativecommons.org/licenses/by/4.0/deed.en", CC_BY_URI),
        ("https://creativecommons.org/licenses/by/4.0/legalcode", CC_BY_URI),
        ("https://creativecommons.org/licenses/by-nc/2.0/uk/", "http://creativecommons.org/licenses/by-nc/2.0/uk/"),
        (
            "https://creativecommons.org/publicdomain/zero/1.0/?ref=x",
            "http://creativecommons.org/publicdomain/zero/1.0/",
        ),
        ("https://rightsstatements.org/page/InC-NC/1.0/?language=en", "http://rightsstatements.org/vocab/InC-NC/1.0/"),
        ("https://creativecommons.org/about/", None),
        ("https://library.example.org/terms", None),
        ("", None),
    ],
)
def test_licence_uri(address, uri):
    assert _licence_uri(address) == uri


def test_manifest_endpoint_states_each_notice_without_a_query_per_image(api_client):
    first = ItemImageFactory(attribution="© Photographer 0")
    part = first.item_part
    repository = part.current_item.repository
    repository.attribution = "© The Library"
    repository.save()
    url = f"/api/v1/iiif/item-parts/{part.id}/manifest"

    data = api_client.get(url).data

    assert data["requiredStatement"]["value"] == {"none": ["© The Library"]}
    assert data["items"][0]["requiredStatement"]["value"] == {"none": ["© Photographer 0"]}
    assert_query_count_constant(
        api_client, url, lambda count: ItemImageFactory.create_batch(count, item_part=part, attribution="© Other")
    )
