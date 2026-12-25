"""The copyright notice of an image: its own where set, else its repository's."""

from dataclasses import dataclass

from apps.manuscripts.models import ItemImage, ItemPart


@dataclass(frozen=True)
class ImageRights:
    """The copyright notice that applies to one image."""

    rights_statement: str
    attribution: str


def resolve(image: ItemImage) -> ImageRights:
    """Each field of *image*'s notice, falling back to its repository's. A part may have no current item."""
    inherited = inherited_rights(image.item_part)
    return ImageRights(
        rights_statement=image.rights_statement or inherited.rights_statement,
        attribution=image.attribution or inherited.attribution,
    )


def inherited_rights(item_part: ItemPart) -> ImageRights:
    """The notice of a part's repository, which its images have unless they set their own."""
    current_item = item_part.current_item
    repository = current_item.repository if current_item else None
    return ImageRights(
        rights_statement=repository.rights_statement if repository else "",
        attribution=repository.attribution if repository else "",
    )
