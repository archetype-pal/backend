"""Which search documents a model write invalidates.

Meilisearch cannot join, so every document copies the related values it needs to
be shown, filtered and faceted — a graph document carries its hand's name, its
scribe's name and its repository. Refreshing only the row's own document would
therefore leave the Hands tab renamed and the Graphs tab still showing the old
name.

`signals.py` registers a pair of receivers per entry; `registry.py` stays the
source of truth for the indexes themselves.

Every model whose values a document copies has an entry, so an editor never has
to know which backoffice page reaches search. Blast radius is not a reason to
leave one out: a chunked sync rebuilds fewer documents than the full reindex it
would otherwise need.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from django.db import models

from apps.annotations.models import Graph
from apps.common.models import Date, Place
from apps.diplomatic.models import CharterEntity
from apps.manuscripts.models import (
    BibliographicSource,
    CatalogueNumber,
    CurrentItem,
    HistoricalItem,
    HistoricalItemDescription,
    HistoricalItemOrigin,
    ImageText,
    ItemFormat,
    ItemImage,
    ItemPart,
    MsDescArea,
    Repository,
)
from apps.scribes.models import Hand, HandDescription, Scribe
from apps.search.types import IndexType
from apps.symbols_structure.models import Allograph, Character, Component, Feature, Position

# All built from ImageText, so one write invalidates the same rows in each.
TEXT_INDEXES = (IndexType.TEXTS, IndexType.CLAUSES, IndexType.PEOPLE, IndexType.PLACES)


@dataclass(frozen=True)
class IndexDependency:
    """Indexes a write invalidates, and which of their source rows to rebuild.

    `resolve` returns source-model pks, which for a fan-out index means the
    parent row rather than the documents. Querysets stay unevaluated so the
    caller can stream them.
    """

    indexes: tuple[IndexType, ...]
    resolve: Callable[[models.Model], Iterable[int]]


Resolver = Callable[[models.Model], Iterable[int]]


def _attr(name: str) -> Resolver:
    """The row's own pk, or a foreign key it carries (None when unset).

    `is not None`, not truthiness: whether a row belongs in an index is the
    registration's `queryset_filter` to decide, not a resolver's.
    """
    return lambda instance: [value] if (value := getattr(instance, name, None)) is not None else []


def _rows(manager: Any, lookup: str, *, multi_valued: bool = False) -> Resolver:
    """Ids of `manager`'s rows whose `lookup` points at the written row.

    `multi_valued` when the lookup crosses a reverse or many-to-many relation,
    where the join can repeat a row; a chain of forward keys cannot, so it
    skips the DISTINCT.
    """

    def resolve(instance: models.Model) -> Any:
        ids = manager.filter(**{lookup: instance.pk}).values_list("id", flat=True)
        return ids.distinct() if multi_valued else ids

    return resolve


def _manuscript_spine(part_lookup: str) -> tuple[IndexDependency, ...]:
    """Every document under the manuscripts reached by one lookup on `ItemPart`.

    A manuscript's historical item, current item, repository and date all reach
    the same rows, differing only in how they filter `ItemPart`.
    """
    return (
        IndexDependency((IndexType.ITEM_PARTS,), _rows(ItemPart.objects, part_lookup)),
        IndexDependency((IndexType.ITEM_IMAGES,), _rows(ItemImage.objects, f"item_part__{part_lookup}")),
        IndexDependency((IndexType.HANDS,), _rows(Hand.objects, f"item_part__{part_lookup}")),
        IndexDependency((IndexType.GRAPHS,), _rows(Graph.all_objects, f"item_image__item_part__{part_lookup}")),
        IndexDependency(TEXT_INDEXES, _rows(ImageText.objects, f"item_image__item_part__{part_lookup}")),
    )


def _annotation_taxonomy(graph_lookup: str, *, multi_valued: bool = False) -> tuple[IndexDependency, ...]:
    """Annotation documents naming a symbol, and the image documents that summarise the same symbols.

    `multi_valued` when `graph_lookup` itself crosses a many-to-many; the image
    lookup always does, through the image's graphs.
    """
    return (
        IndexDependency((IndexType.GRAPHS,), _rows(Graph.all_objects, graph_lookup, multi_valued=multi_valued)),
        IndexDependency(
            (IndexType.ITEM_IMAGES,), _rows(ItemImage.objects, f"graphs__{graph_lookup}", multi_valued=True)
        ),
    )


def _catalogue_described(part_lookup: str, *, multi_valued: bool = False) -> tuple[IndexDependency, ...]:
    """Documents printing a manuscript's catalogue numbers (graph and image documents do not).

    `multi_valued` when one manuscript can reach the written row through
    several catalogue numbers.
    """
    return (
        IndexDependency((IndexType.ITEM_PARTS,), _rows(ItemPart.objects, part_lookup, multi_valued=multi_valued)),
        IndexDependency(
            (IndexType.HANDS,), _rows(Hand.objects, f"item_part__{part_lookup}", multi_valued=multi_valued)
        ),
        IndexDependency(
            TEXT_INDEXES, _rows(ImageText.objects, f"item_image__item_part__{part_lookup}", multi_valued=multi_valued)
        ),
    )


# Graph and GraphComponent are absent on purpose: one graph write fans out into
# many component writes in the same request, which needs the coalescing their
# receivers in `signals.py` already do.
DEPENDENCIES: dict[type[models.Model], tuple[IndexDependency, ...]] = {
    ItemImage: (
        IndexDependency((IndexType.ITEM_IMAGES,), _attr("pk")),
        # An item-part document counts its images, so adding or removing one changes it.
        IndexDependency((IndexType.ITEM_PARTS,), _attr("item_part_id")),
        IndexDependency((IndexType.GRAPHS,), _rows(Graph.all_objects, "item_image_id")),
        IndexDependency(TEXT_INDEXES, _rows(ImageText.objects, "item_image_id")),
    ),
    ImageText: (
        IndexDependency((IndexType.TEXTS, IndexType.PEOPLE, IndexType.PLACES), _attr("pk")),
        # A clause document carries both of the image's texts, so editing one side rebuilds both.
        IndexDependency(
            (IndexType.CLAUSES,),
            lambda o: ImageText.objects.filter(item_image_id=o.item_image_id).values_list("id", flat=True),
        ),
    ),
    Hand: (
        IndexDependency((IndexType.HANDS,), _attr("pk")),
        IndexDependency((IndexType.GRAPHS,), _rows(Graph.all_objects, "hand_id")),
    ),
    # Edited through their own endpoint, so a Hand save never reindexes them.
    HandDescription: (IndexDependency((IndexType.HANDS,), _attr("hand_id")),),
    Place: (
        IndexDependency((IndexType.HANDS,), _rows(Hand.objects, "place_id")),
        IndexDependency((IndexType.GRAPHS,), _rows(Graph.all_objects, "hand__place_id")),
        *_manuscript_spine("current_item__repository__place_id"),
        IndexDependency((IndexType.SCRIBES,), _rows(Scribe.objects, "scriptorium_id")),
        IndexDependency(
            (IndexType.ITEM_PARTS,), _rows(ItemPart.objects, "historical_item__origins__place_id", multi_valued=True)
        ),
    ),
    Scribe: (
        IndexDependency((IndexType.SCRIBES,), _attr("pk")),
        IndexDependency((IndexType.HANDS,), _rows(Hand.objects, "scribe_id")),
        IndexDependency((IndexType.GRAPHS,), _rows(Graph.all_objects, "hand__scribe_id")),
    ),
    ItemPart: (
        IndexDependency((IndexType.ITEM_PARTS,), _attr("pk")),
        IndexDependency((IndexType.ITEM_IMAGES,), _rows(ItemImage.objects, "item_part_id")),
        IndexDependency((IndexType.HANDS,), _rows(Hand.objects, "item_part_id")),
        IndexDependency((IndexType.GRAPHS,), _rows(Graph.all_objects, "item_image__item_part_id")),
        IndexDependency(TEXT_INDEXES, _rows(ImageText.objects, "item_image__item_part_id")),
    ),
    MsDescArea: (IndexDependency((IndexType.ITEM_PARTS,), _attr("item_part_id")),),
    HistoricalItemOrigin: (
        IndexDependency(
            (IndexType.ITEM_PARTS,), _rows(ItemPart.objects, "historical_item__origins__id", multi_valued=True)
        ),
    ),
    HistoricalItemDescription: (
        IndexDependency(
            (IndexType.ITEM_PARTS,), _rows(ItemPart.objects, "historical_item__descriptions__id", multi_valued=True)
        ),
    ),
    HistoricalItem: _manuscript_spine("historical_item_id"),
    CurrentItem: _manuscript_spine("current_item_id"),
    Repository: _manuscript_spine("current_item__repository_id"),
    Date: (
        *_manuscript_spine("historical_item__date_id"),
        # A hand document and its graphs carry the hand's *own* date, and the scribe document its period.
        IndexDependency((IndexType.HANDS,), _rows(Hand.objects, "date_id")),
        IndexDependency((IndexType.GRAPHS,), _rows(Graph.all_objects, "hand__date_id")),
        IndexDependency((IndexType.SCRIBES,), _rows(Scribe.objects, "period_id")),
    ),
    Allograph: _annotation_taxonomy("allograph_id"),
    Character: _annotation_taxonomy("allograph__character_id"),
    Component: _annotation_taxonomy("components__id", multi_valued=True),
    Feature: _annotation_taxonomy("graphcomponent__features__id", multi_valued=True),
    Position: _annotation_taxonomy("positions__id", multi_valued=True),
    CatalogueNumber: _catalogue_described("historical_item__catalogue_numbers__id"),
    BibliographicSource: (
        *_catalogue_described("historical_item__catalogue_numbers__catalogue_id", multi_valued=True),
        IndexDependency(
            (IndexType.ITEM_PARTS,),
            _rows(ItemPart.objects, "historical_item__descriptions__source_id", multi_valued=True),
        ),
    ),
    ItemFormat: (IndexDependency((IndexType.ITEM_PARTS,), _rows(ItemPart.objects, "historical_item__format_id")),),
    # A text document lists the granters, beneficiaries and witnesses approved for it.
    CharterEntity: (IndexDependency((IndexType.TEXTS,), _attr("image_text_id")),),
}
