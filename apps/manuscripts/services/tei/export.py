"""Assemble the TEI P5 documents a reader can download: a charter's text, or a part's msDesc areas."""

from dataclasses import dataclass, field

from django.conf import settings

from apps.common.services.site_labels import get_site_title
from apps.manuscripts.models import ImageText, ItemPart

from .data_dpt_to_tei import data_dpt_to_tei
from .description import tei_description_body
from .document import wrap_msdesc_document, wrap_tei_document
from .p5 import to_valid_p5
from .validate import validate_tei_wellformed


def export_image_text(text: ImageText) -> str:
    """The text as a standalone TEI document that names its charter.

    A publication format, not the stored one: `to_valid_p5` drops what TEI has no place for.
    """
    image = text.item_image
    part = image.item_part
    item = part.current_item
    place = item.repository.place if item else None
    label = ", ".join(filter(None, [part.display_label(), image.locus or f"image {image.pk}"]))
    return wrap_tei_document(
        to_valid_p5(data_dpt_to_tei(text.content or "")),
        title=f"{text.get_type_display()} of {label}",
        manuscript={
            "settlement": place.name if place else "",
            "repository": item.repository.name if item else "",
            "idno": item.shelfmark if item else "",
        },
        url=f"{settings.FRONTEND_URL.rstrip('/')}/manuscripts/{part.pk}/images/{image.pk}",
        site_title=get_site_title(),
    )


@dataclass
class MsDescExport:
    #: The assembled document, or None when no area survived.
    document: str | None
    #: Well-formedness errors per area (or `description[i]`), for the fragments that were skipped.
    malformed: dict[str, list[dict]] = field(default_factory=dict)


def export_msdesc(part: ItemPart, *, published_only: bool) -> MsDescExport:
    """Build the TEI document for `part`, skipping fragments that are not well-formed XML.

    Nothing on the write path enforces well-formedness and the wrapper inserts
    content verbatim, so one malformed draft would otherwise make the whole
    download unparseable. Filtering happens in Python over `.all()` so a
    caller's `msdesc_areas` prefetch is reused. Legacy HTML descriptions are
    skipped, not converted: they are not TEI.
    """
    fragments: dict[str, str] = {}
    malformed: dict[str, list[dict]] = {}
    for area in part.msdesc_areas.all():
        content = (area.content or "").strip()
        if not content or (published_only and not area.is_published):
            continue
        if errors := validate_tei_wellformed(content):
            malformed[area.area] = errors
        else:
            fragments[area.area] = content

    descriptions: list[str] = []
    for index, row in enumerate(part.historical_item.descriptions.all()):
        body = tei_description_body(row.content or "")
        if body is None:
            continue
        if errors := validate_tei_wellformed(body):
            malformed[f"description[{index}]"] = errors
        else:
            descriptions.append(body)

    if not fragments:
        return MsDescExport(document=None, malformed=malformed)
    document = wrap_msdesc_document(
        fragments,
        title=part.display_label(),
        source_note=f"Archetype ItemPart #{part.pk}.",
        site_title=get_site_title(),
        descriptions=descriptions,
    )
    return MsDescExport(document=document, malformed=malformed)
