"""The copyright notice of an image: its own where set, else its repository's."""

from dataclasses import dataclass

from apps.manuscripts.models import ItemImage


@dataclass(frozen=True)
class ImageRights:
    """The copyright notice that applies to one image."""

    rights_statement: str
    attribution: str


def resolve(image: ItemImage) -> ImageRights:
    """Each field of *image*'s notice, falling back to its repository's. A part may have no current item."""
    current_item = image.item_part.current_item
    repository = current_item.repository if current_item else None
    return ImageRights(
        rights_statement=image.rights_statement or (repository.rights_statement if repository else ""),
        attribution=image.attribution or (repository.attribution if repository else ""),
    )
