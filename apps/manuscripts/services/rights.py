"""Reproduction rights — resolving them, and answering who may republish what.

The point of putting this in code rather than a spreadsheet is that
redistribution eligibility becomes *queryable* rather than remembered. A dataset
release asks `may_redistribute_crops(image)` and gets a defensible answer; a
funder asking "do you hold the rights?" gets `manage.py rights_report`.

Nothing here grants anything. Every field it reads starts at `unknown`, so the
honest default is refusal, and clearing an archive means recording that someone
actually asked and got an answer in writing.
"""

from dataclasses import dataclass, replace
from typing import cast

from apps.manuscripts.models import ItemImage, ItemPart, Repository


@dataclass(frozen=True)
class ImageRights:
    """The reproduction terms that apply to one image."""

    repository: str
    rights_statement: str
    attribution: str
    derivative_release: str

    @property
    def crops_redistributable(self) -> bool:
        return self.derivative_release == cast(str, Repository.DerivativeRelease.PERMITTED)


def resolve(image: ItemImage) -> ImageRights:
    """Terms for *image*: each field of its notice falls back to its repository's."""
    inherited = inherited_rights(image.item_part)
    return replace(
        inherited,
        rights_statement=image.rights_statement or inherited.rights_statement,
        attribution=image.attribution or inherited.attribution,
    )


def inherited_rights(item_part: ItemPart) -> ImageRights:
    """The terms of a part's repository, which its images have unless they set their own. A part may have none."""
    current_item = item_part.current_item
    repository = current_item.repository if current_item else None
    return ImageRights(
        repository=repository.label if repository else "",
        rights_statement=repository.rights_statement if repository else "",
        attribution=repository.attribution if repository else "",
        derivative_release=(
            repository.derivative_release if repository else cast(str, Repository.DerivativeRelease.UNKNOWN)
        ),
    )


def may_redistribute_crops(image: ItemImage) -> bool:
    """Whether cropped pixels from *image* may be published.

    Deliberately the strict reading: anything not cleared in writing is refused.
    """
    return resolve(image).crops_redistributable


@dataclass(frozen=True)
class RepositoryClearance:
    """One repository's clearance state, and how much of the corpus it gates."""

    repository: str
    name: str
    derivative_release: str
    has_rights_statement: bool
    has_attribution: bool
    images: int
    annotated_images: int
    notes: str

    @property
    def cleared(self) -> bool:
        return self.derivative_release == cast(str, Repository.DerivativeRelease.PERMITTED)


def clearance_summary() -> list[RepositoryClearance]:
    """Per-repository clearance, for the report command and for W0.2's gate."""
    rows = []
    for repository in Repository.objects.all():
        images = ItemImage.objects.filter(item_part__current_item__repository=repository)
        rows.append(
            RepositoryClearance(
                repository=repository.label,
                name=repository.name,
                derivative_release=repository.derivative_release,
                has_rights_statement=bool(repository.rights_statement),
                has_attribution=bool(repository.attribution),
                images=images.count(),
                annotated_images=images.filter(graphs__annotation_type="image").distinct().count(),
                notes=repository.rights_notes,
            )
        )
    return rows
