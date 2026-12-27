"""Golden tests for the per-IndexType document builders.

One builder per test, asserting the document shape on a minimal factory graph.
The text-derived fan-out builders (clauses, people, places) are covered in
test_annotation_id_documents.py; `test_registry_drift.py` checks that every
registered attribute is emitted by every builder.
"""

import json

import pytest

from apps.manuscripts.tests.factories import image_text, text_region
from apps.search.documents.graphs import build_graph_document
from apps.search.documents.hands import build_hand_document
from apps.search.documents.item_images import build_item_image_document
from apps.search.documents.item_parts import build_item_part_document
from apps.search.documents.scribes import build_scribe_document
from apps.search.documents.texts import build_text_document
from apps.search.documents.utils import natural_sort_key
from apps.search.types import IndexType


@pytest.mark.django_db
def test_item_part_builder_emits_minimal_doc():
    from apps.common.tests.factories import PlaceFactory
    from apps.manuscripts.tests.factories import (
        CurrentItemFactory,
        HistoricalItemFactory,
        ItemPartFactory,
        RepositoryFactory,
    )

    repo = RepositoryFactory(name="Test Repo", place=PlaceFactory(name="Glasgow"))
    ci = CurrentItemFactory(repository=repo, shelfmark="MS 1")
    hi = HistoricalItemFactory(type="charter")
    part = ItemPartFactory(historical_item=hi, current_item=ci)

    doc = build_item_part_document(part)

    assert doc["id"] == part.id
    assert doc["shelfmark"] == "MS 1"
    assert doc["repository_name"] == "Test Repo"
    assert doc["repository_city"] == "Glasgow"
    assert doc["type"] == "Charter"
    assert doc["number_of_images"] == 0
    assert doc["image_availability"] == "Without images"
    assert "display_label" in doc


@pytest.mark.django_db
def test_item_part_builder_lists_its_descriptions_as_plain_text_in_order():
    from apps.manuscripts.tests.factories import HistoricalItemDescriptionFactory, ItemPartFactory

    part = ItemPartFactory()
    HistoricalItemDescriptionFactory(
        historical_item=part.historical_item, source__label="G.", content="<p>Psalter &amp; prayers</p>"
    )
    HistoricalItemDescriptionFactory(
        historical_item=part.historical_item, source__label="S.", content="<p>Bond <em>1878</em></p>"
    )

    doc = build_item_part_document(part)

    assert doc["description"] == ["Psalter & prayers", "Bond 1878"]
    assert doc["description_source"] == "G."


@pytest.mark.django_db
def test_item_part_builder_skips_descriptions_without_text():
    from apps.manuscripts.tests.factories import HistoricalItemDescriptionFactory, ItemPartFactory

    part = ItemPartFactory()
    HistoricalItemDescriptionFactory(historical_item=part.historical_item, source__label="DigiPal", content="<p> </p>")
    HistoricalItemDescriptionFactory(historical_item=part.historical_item, source__label="G.", content="Gospels")

    blank = ItemPartFactory()
    HistoricalItemDescriptionFactory(historical_item=blank.historical_item, content="<p></p>")

    doc = build_item_part_document(part)
    blank_doc = build_item_part_document(blank)

    assert doc["description"] == ["Gospels"]
    assert doc["description_source"] == "G."
    assert "description" not in blank_doc
    assert "description_source" not in blank_doc


@pytest.mark.django_db
def test_item_image_builder_emits_minimal_doc():
    from apps.common.tests.factories import PlaceFactory
    from apps.manuscripts.tests.factories import (
        CurrentItemFactory,
        ItemImageFactory,
        ItemPartFactory,
        RepositoryFactory,
    )

    repo = RepositoryFactory(name="National Records of Scotland", label="NRS", place=PlaceFactory(name="Edinburgh"))
    ci = CurrentItemFactory(repository=repo, shelfmark="GD55/44")
    part = ItemPartFactory(current_item=ci)
    img = ItemImageFactory(item_part=part, locus="face")
    doc = build_item_image_document(img)

    assert doc["id"] == img.id
    assert doc["locus"] == "face"
    assert doc["item_part"] == img.item_part_id
    assert doc["display_label"] == "NRS GD55/44"
    assert doc["repository_name"] == "National Records of Scotland"
    assert doc["shelfmark"] == "GD55/44"
    assert doc["number_of_annotations"] == 0
    assert doc["components"] == []
    assert doc["features"] == []
    assert doc["positions"] == []
    assert doc["tags"] == []


@pytest.mark.django_db
def test_item_part_origin_places_join_the_msdesc_ones_once():
    from apps.common.tests.factories import PlaceFactory
    from apps.manuscripts.models import MsDescArea
    from apps.manuscripts.tests.factories import HistoricalItemOriginFactory, ItemPartFactory, MsDescAreaFactory

    part = ItemPartFactory()
    MsDescAreaFactory(
        item_part=part,
        area=MsDescArea.Area.HISTORY,
        content="<history><origin><origPlace><settlement>Worcester</settlement></origPlace></origin></history>",
        is_published=True,
    )
    HistoricalItemOriginFactory(historical_item=part.historical_item, place=PlaceFactory(name="Worcester"))
    HistoricalItemOriginFactory(historical_item=part.historical_item, place=PlaceFactory(name="Exeter"))

    doc = build_item_part_document(part)

    assert doc["origin_place"] == ["Worcester", "Exeter"]


@pytest.mark.django_db
def test_item_part_origin_places_differing_only_by_case_are_one_value():
    from apps.common.tests.factories import PlaceFactory
    from apps.manuscripts.models import MsDescArea
    from apps.manuscripts.tests.factories import HistoricalItemOriginFactory, ItemPartFactory, MsDescAreaFactory

    part = ItemPartFactory()
    MsDescAreaFactory(
        item_part=part,
        area=MsDescArea.Area.HISTORY,
        content="<history><origin><origPlace><settlement>worcester</settlement></origPlace></origin></history>",
        is_published=True,
    )
    HistoricalItemOriginFactory(historical_item=part.historical_item, place=PlaceFactory(name="Worcester"))

    assert build_item_part_document(part)["origin_place"] == ["worcester"]


@pytest.mark.django_db
def test_scribe_builder_emits_minimal_doc():
    from apps.common.tests.factories import DateFactory, PlaceFactory
    from apps.scribes.tests.factories import ScribeFactory

    scribe = ScribeFactory(
        name="John of Glasgow",
        period=DateFactory(date="s. xii med.", min_weight=1140, max_weight=1160),
        scriptorium=PlaceFactory(name="Glasgow Cathedral"),
    )
    doc = build_scribe_document(scribe)

    assert doc == {
        "id": scribe.id,
        "name": "John of Glasgow",
        "period": "s. xii med.",
        "date_min": 1140,
        "date_max": 1160,
        "scriptorium": "Glasgow Cathedral",
    }


@pytest.mark.django_db
def test_scribe_builder_leaves_out_an_unset_period():
    from apps.scribes.tests.factories import ScribeFactory

    doc = build_scribe_document(ScribeFactory(period=None))

    assert {"period", "date_min", "date_max"}.isdisjoint(doc)


@pytest.mark.django_db
def test_hand_builder_emits_minimal_doc():
    from apps.common.tests.factories import PlaceFactory
    from apps.scribes.tests.factories import HandDescriptionFactory, HandFactory

    hand = HandFactory(name="Main hand", place=PlaceFactory(name="Glasgow"))
    HandDescriptionFactory(hand=hand, content="round caroline")
    doc = build_hand_document(hand)

    assert doc["id"] == hand.id
    assert doc["name"] == "Main hand"
    assert doc["place"] == "Glasgow"
    assert doc["description"] == "round caroline"
    assert "catalogue_numbers" in doc
    assert isinstance(doc["catalogue_numbers"], list)
    # The hand's own date, as the string and the numeric bounds the date window filters on.
    assert doc["date"] == hand.date.date
    assert (doc["date_min"], doc["date_max"]) == (hand.date.min_weight, hand.date.max_weight)


@pytest.mark.django_db
def test_hand_builder_carries_its_manuscripts_date_beside_its_own():
    from apps.common.tests.factories import DateFactory
    from apps.manuscripts.tests.factories import HistoricalItemFactory, ItemPartFactory
    from apps.scribes.tests.factories import HandFactory

    manuscript_date = DateFactory(date="1165 X 1171", min_weight=1165, max_weight=1171)
    hand = HandFactory(
        item_part=ItemPartFactory(historical_item=HistoricalItemFactory(date=manuscript_date)),
        date=DateFactory(date="s. xii", min_weight=1100, max_weight=1199),
    )

    doc = build_hand_document(hand)

    assert (doc["date"], doc["date_min"], doc["date_max"]) == ("s. xii", 1100, 1199)
    assert (doc["manuscript_date"], doc["manuscript_date_min"], doc["manuscript_date_max"]) == (
        "1165 X 1171",
        1165,
        1171,
    )


@pytest.mark.django_db
def test_graph_builder_carries_its_hands_date_beside_the_manuscripts():
    from apps.annotations.tests.factories import GraphFactory
    from apps.common.tests.factories import DateFactory
    from apps.manuscripts.tests.factories import HistoricalItemFactory, ItemImageFactory, ItemPartFactory
    from apps.scribes.tests.factories import HandFactory

    manuscript_date = DateFactory(date="1189 X 1195", min_weight=1189, max_weight=1195)
    part = ItemPartFactory(historical_item=HistoricalItemFactory(date=manuscript_date))
    hand = HandFactory(item_part=part, date=DateFactory(date="s. xii ex.", min_weight=1180, max_weight=1200))
    graph = GraphFactory(item_image=ItemImageFactory(item_part=part), hand=hand)

    doc = build_graph_document(graph)

    assert (doc["date"], doc["date_min"], doc["date_max"]) == ("1189 X 1195", 1189, 1195)
    assert (doc["hand_date"], doc["hand_date_min"], doc["hand_date_max"]) == ("s. xii ex.", 1180, 1200)


@pytest.mark.django_db
def test_hand_builder_leaves_out_the_internal_note():
    from apps.scribes.tests.factories import HandFactory

    doc = build_hand_document(HandFactory(internal_note="Staff only remark."))

    assert "Staff only remark." not in json.dumps(doc)


@pytest.mark.django_db
def test_item_image_builder_carries_the_manuscript_date_bounds():
    from apps.common.tests.factories import DateFactory
    from apps.manuscripts.tests.factories import HistoricalItemFactory, ItemImageFactory, ItemPartFactory

    date = DateFactory(date="c. 1150", min_weight=1140, max_weight=1160)
    image = ItemImageFactory(item_part=ItemPartFactory(historical_item=HistoricalItemFactory(date=date)))

    doc = build_item_image_document(image)

    assert doc["date"] == "c. 1150"
    assert (doc["date_min"], doc["date_max"]) == (1140, 1160)


@pytest.mark.django_db
def test_hand_builder_joins_multiple_descriptions():
    from apps.scribes.tests.factories import HandDescriptionFactory, HandFactory

    hand = HandFactory(name="Main hand")
    HandDescriptionFactory(hand=hand, content="First description.")
    HandDescriptionFactory(hand=hand, content="Second description.")
    doc = build_hand_document(hand)

    assert "First description." in doc["description"]
    assert "Second description." in doc["description"]


@pytest.mark.django_db
def test_hand_builder_strips_html_from_descriptions():
    from apps.scribes.tests.factories import HandDescriptionFactory, HandFactory

    hand = HandFactory(name="Main hand")
    HandDescriptionFactory(hand=hand, content="<p>insular</p>")
    HandDescriptionFactory(hand=hand, content="<p>round <em>caroline</em></p>")
    doc = build_hand_document(hand)

    assert doc["description"] == "insular round caroline"


@pytest.mark.django_db
def test_graph_builder_emits_minimal_doc():
    from apps.manuscripts.tests.factories import (
        CurrentItemFactory,
        ItemImageFactory,
        ItemPartFactory,
        RepositoryFactory,
    )

    repo = RepositoryFactory(label="BL")
    ci = CurrentItemFactory(repository=repo, shelfmark="Cotton Ch. xviii.13")
    part = ItemPartFactory(current_item=ci)
    img = ItemImageFactory(item_part=part)
    g = text_region(
        img,
        annotation={"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[]]}},
        annotation_type="editorial",
    )

    doc = build_graph_document(g)

    assert doc["id"] == g.id
    assert doc["item_image"] == img.id
    assert doc["item_part"] == img.item_part_id
    assert doc["display_label"] == "BL Cotton Ch. xviii.13"
    assert doc["is_annotated"] is False
    assert doc["components"] == []
    assert doc["features"] == []
    assert doc["positions"] == []
    assert "Polygon" in doc["coordinates"]


@pytest.mark.django_db
def test_graph_builder_writes_the_glyph_s_search_vector():
    from apps.annotations.tests.factories import GraphFactory
    from apps.vision.models import GlyphEmbedding
    from apps.vision.services import glyph_search

    g = GraphFactory()
    for part in glyph_search.PARTS:
        GlyphEmbedding.objects.create(
            graph=g,
            encoder=part.encoder,
            model_name=part.encoder,
            model_version=part.model_version,
            dimensions=part.dimensions,
            vector=GlyphEmbedding.pack([1.0] * part.dimensions),
            crop_digest=GlyphEmbedding.crop_digest_for(g),
        )

    doc = build_graph_document(g)

    assert doc["has_glyph_vector"] is True
    assert doc["_vectors"] == {"glyph": glyph_search.search_vector(g)}
    assert len(doc["_vectors"]["glyph"]) == glyph_search.DIMENSIONS


@pytest.mark.django_db
def test_graph_builder_drops_the_vector_of_a_redrawn_glyph():
    """Its vectors were made from the old outline, and would find letters like that."""
    from apps.annotations.tests.factories import GraphFactory
    from apps.vision.models import GlyphEmbedding
    from apps.vision.services import glyph_search

    g = GraphFactory()
    for part in glyph_search.PARTS:
        GlyphEmbedding.objects.create(
            graph=g,
            encoder=part.encoder,
            model_name=part.encoder,
            model_version=part.model_version,
            dimensions=part.dimensions,
            vector=GlyphEmbedding.pack([1.0] * part.dimensions),
            crop_digest=GlyphEmbedding.crop_digest_for(g),
        )
    g.annotation = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [1, 2]}}
    g.save()

    doc = build_graph_document(g)

    assert doc["has_glyph_vector"] is False
    assert doc["_vectors"] == {"glyph": None}


@pytest.mark.django_db
def test_graph_builder_writes_null_for_a_glyph_without_a_search_vector():
    """Null, not left out: once the index has the embedder, Meilisearch refuses a document without the key."""
    from apps.annotations.tests.factories import GraphFactory

    doc = build_graph_document(GraphFactory())

    assert doc["has_glyph_vector"] is False
    assert doc["_vectors"] == {"glyph": None}


@pytest.mark.django_db
def test_graph_builder_emits_sortable_manuscript_context():
    """Graph docs carry the manuscript context palaeographers sort grid results by.

    date_min/date_max must be ints, not strings: they are numeric sort weights,
    and get_attr() would stringify them into a lexicographic ordering.
    """
    from apps.annotations.models import Graph
    from apps.common.tests.factories import DateFactory, PlaceFactory
    from apps.manuscripts.tests.factories import (
        CurrentItemFactory,
        HistoricalItemFactory,
        ItemImageFactory,
        ItemPartFactory,
        RepositoryFactory,
    )
    from apps.scribes.tests.factories import HandFactory, ScribeFactory

    repo = RepositoryFactory(label="NRS", place=PlaceFactory(name="Edinburgh"))
    ci = CurrentItemFactory(repository=repo, shelfmark="GD55/44")
    date = DateFactory(date="1189 X 1195", min_weight=1189, max_weight=1195)
    hi = HistoricalItemFactory(type="charter", date=date)
    part = ItemPartFactory(current_item=ci, historical_item=hi)
    img = ItemImageFactory(item_part=part, locus="dorse")
    scribe = ScribeFactory(name="Scribe of Melrose")
    hand = HandFactory(name="Main hand", item_part=part, scribe=scribe)
    g = Graph.objects.create(
        item_image=img,
        hand=hand,
        annotation={"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[]]}},
        annotation_type="editorial",
    )

    doc = build_graph_document(g)

    assert doc["locus"] == "dorse"
    assert doc["type"] == "Charter"
    assert doc["scribe"] == "Scribe of Melrose"
    assert doc["hand_name"] == "Main hand"
    assert doc["date_min"] == 1189
    assert doc["date_max"] == 1195
    assert isinstance(doc["date_min"], int)
    assert isinstance(doc["date_max"], int)


@pytest.mark.django_db
def test_graph_builder_names_no_scribe_for_a_hand_under_the_placeholder():
    """DigiPal parked the hands it could not attribute under scribe -1, which is not a scribe."""
    from apps.annotations.tests.factories import GraphFactory
    from apps.scribes.tests.factories import HandFactory, ScribeFactory

    placeholder = ScribeFactory(pk=-1, name="[name] update records relations later")
    graph = GraphFactory(hand=HandFactory(name="Main hand", scribe=placeholder))

    doc = build_graph_document(graph)

    assert "scribe" not in doc
    assert doc["hand_name"] == "Main hand"


@pytest.mark.django_db
def test_graph_builder_allograph_label_formatting():
    """Allograph facet labels in search documents combine character and allograph names."""
    from apps.annotations.models import Graph
    from apps.manuscripts.tests.factories import ItemImageFactory
    from apps.symbols_structure.tests.factories import AllographFactory, CharacterFactory

    img = ItemImageFactory()

    char_a = CharacterFactory(name="a")
    allo_a = AllographFactory(character=char_a, name="double-compartment a")
    g1 = Graph.objects.create(
        item_image=img,
        allograph=allo_a,
        annotation={"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[]]}},
        annotation_type="editorial",
    )
    doc1 = build_graph_document(g1)
    assert doc1["allograph"] == "a, double-compartment a"
    assert doc1["character"] == "a"

    char_b = CharacterFactory(name="b")
    allo_b = AllographFactory(character=char_b, name="b")
    g2 = Graph.objects.create(
        item_image=img,
        allograph=allo_b,
        annotation={"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[]]}},
        annotation_type="editorial",
    )
    doc2 = build_graph_document(g2)
    assert doc2["allograph"] == "b"
    assert doc2["character"] == "b"

    g3 = Graph.objects.create(
        item_image=img,
        allograph=None,
        annotation={"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[]]}},
        annotation_type="editorial",
    )
    doc3 = build_graph_document(g3)
    assert "allograph" not in doc3
    assert "character" not in doc3


@pytest.mark.django_db
def test_text_builder_emits_minimal_doc():
    from apps.manuscripts.models import ImageText
    from apps.manuscripts.tests.factories import ImageTextFactory

    text = ImageTextFactory(content="<p>plain text</p>", type=ImageText.Type.TRANSCRIPTION)
    doc = build_text_document(text)

    assert doc["id"] == text.id
    assert doc["text_type"] == ImageText.Type.TRANSCRIPTION
    assert "<p>" not in doc["content"]
    assert "plain text" in doc["content"]
    assert doc["item_image"] == text.item_image_id
    assert doc["status"] == ImageText.Status.DRAFT
    assert doc["places"] == []
    assert doc["people"] == []
    assert doc["annotation_id"] is None


@pytest.mark.parametrize(
    ("shelfmarks", "expected"),
    [
        (["MS 10", "MS 2", "MS 1"], ["MS 1", "MS 2", "MS 10"]),
        (["Add. 10000", "Add. 999", "add. 5"], ["add. 5", "Add. 999", "Add. 10000"]),  # case does not split the run
        (["B 2 x 3", "B 2 x 10"], ["B 2 x 3", "B 2 x 10"]),
    ],
)
def test_natural_sort_key_orders_digit_runs_numerically(shelfmarks, expected):
    assert sorted(shelfmarks, key=natural_sort_key) == expected


@pytest.mark.django_db
def test_hand_builder_names_the_scribe_but_not_the_placeholder():
    from apps.scribes.tests.factories import HandFactory, ScribeFactory

    assert build_hand_document(HandFactory(scribe=ScribeFactory(name="Eadwig Basan")))["scribe"] == "Eadwig Basan"
    assert "scribe" not in build_hand_document(HandFactory(scribe=ScribeFactory(pk=-1)))


@pytest.mark.django_db
def test_hand_builder_reads_html_codes_as_characters():
    from apps.scribes.tests.factories import HandDescriptionFactory, HandFactory

    hand = HandFactory()
    HandDescriptionFactory(hand=hand, content="<p>Round&nbsp;hand &amp; pointed</p>")
    assert build_hand_document(hand)["description"] == "Round hand & pointed"


def test_natural_sort_key_keeps_none():
    assert natural_sort_key(None) is None


@pytest.mark.django_db
def test_builders_emit_the_shelfmark_sort_key():
    from apps.manuscripts.tests.factories import CurrentItemFactory, ItemImageFactory, ItemPartFactory
    from apps.scribes.tests.factories import HandFactory

    part = ItemPartFactory(current_item=CurrentItemFactory(shelfmark="MS 2"))
    image = ItemImageFactory(item_part=part)
    hand = HandFactory(item_part=part)

    for doc in (build_item_part_document(part), build_item_image_document(image), build_hand_document(hand)):
        assert doc["shelfmark"] == "MS 2"
        assert doc["shelfmark_sort"] == natural_sort_key("MS 2")


@pytest.mark.django_db
def test_item_part_builder_emits_the_part_locus_and_its_sort_key():
    from apps.manuscripts.tests.factories import ItemPartFactory

    doc = build_item_part_document(ItemPartFactory(current_item_locus=" fols. 119–200 "))

    assert doc["locus"] == "fols. 119–200"
    assert doc["locus_sort"] == natural_sort_key("fols. 119–200")


@pytest.mark.django_db
def test_item_part_builder_drops_a_blank_locus():
    from apps.manuscripts.tests.factories import ItemPartFactory

    doc = build_item_part_document(ItemPartFactory(current_item_locus="  "))

    assert "locus" not in doc
    assert "locus_sort" not in doc


@pytest.mark.django_db
@pytest.mark.parametrize("index_type", [IndexType.ITEM_PARTS, IndexType.HANDS, IndexType.TEXTS, IndexType.CLAUSES])
def test_catalogue_numbers_are_a_list_on_every_index(index_type):
    """One shape everywhere: `["Ker 236", …]`, each number prefixed with its source."""
    from apps.manuscripts.tests.factories import CatalogueNumberFactory, ItemImageFactory
    from apps.scribes.tests.factories import HandFactory
    from apps.search.registry import INDEX_REGISTRY, get_queryset_for_index

    image = ItemImageFactory()
    # Numbered here, not by the factory's sequence: catalogue numbers sort as text, so
    # "Cat. 10" would come before "Cat. 9" whenever the sequence crossed a power of ten.
    first = CatalogueNumberFactory(historical_item=image.item_part.historical_item, number="1")
    second = CatalogueNumberFactory(historical_item=image.item_part.historical_item, number="2")
    HandFactory(item_part=image.item_part)
    image_text(image, '<p><seg type="address">x</seg></p>', status="Live")

    documents = [doc for obj in get_queryset_for_index(index_type) for doc in INDEX_REGISTRY[index_type].documents(obj)]

    assert documents
    assert all(doc["catalogue_numbers"] == [str(first), str(second)] for doc in documents)


@pytest.mark.django_db
@pytest.mark.parametrize("index_type", [IndexType.ITEM_PARTS, IndexType.HANDS])
def test_catalogue_numbers_sort_by_number(index_type):
    from apps.manuscripts.tests.factories import CatalogueNumberFactory, ItemPartFactory
    from apps.scribes.tests.factories import HandFactory
    from apps.search.registry import INDEX_REGISTRY, get_queryset_for_index

    first = CatalogueNumberFactory(historical_item=ItemPartFactory().historical_item, number="9")
    CatalogueNumberFactory(historical_item=ItemPartFactory().historical_item, number="10", catalogue=first.catalogue)
    # As text, 11 comes before 8; the manuscript still belongs under 8.
    several = ItemPartFactory().historical_item
    for number in ("11", "8"):
        CatalogueNumberFactory(historical_item=several, number=number, catalogue=first.catalogue)
    unnumbered = ItemPartFactory()
    for item_part in type(unnumbered).objects.all():
        HandFactory(item_part=item_part)

    registration = INDEX_REGISTRY[index_type]
    documents = [doc for obj in get_queryset_for_index(index_type) for doc in registration.documents(obj)]
    key = registration.sort_attribute("catalogue_numbers")
    ordered = sorted((doc for doc in documents if key in doc), key=lambda doc: doc[key])

    numbers = [[number.split()[-1] for number in doc["catalogue_numbers"]] for doc in ordered]
    assert numbers == [["11", "8"], ["9"], ["10"]]
    assert len(documents) == 4
