"""One document per clause on an image, holding its transcription and its translation.

A clause is marked up once in the image's Transcription and again in its
Translation. The transcription's row owns the document and the translation's row
adds only the clauses nobody transcribed, so each clause is counted once.
"""

from collections import Counter

from apps.manuscripts.models import ImageText
from apps.search.documents.dpt_parser import extract_clauses
from apps.search.documents.utils import drop_none, region_coordinates, text_context

ClauseKey = tuple[str, int]


def _by_type_ordinal(text: ImageText | None) -> dict[ClauseKey, dict]:
    """The text's clauses keyed by (type, ordinal within that type).

    That pair is the one identity a clause keeps across an image's
    Transcription and its Translation, which mark up the same clauses in the
    same order over the same image regions.
    """
    seen: Counter = Counter()
    keyed = {}
    for clause in extract_clauses(text.content) if text and text.content else []:
        key = (clause["type"], seen[clause["type"]])
        seen[clause["type"]] += 1
        keyed[key] = clause
    return keyed


def _other_text(obj: ImageText) -> ImageText | None:
    """The image's other text; an image holds at most one Transcription and one Translation."""
    return next((text for text in obj.item_image.texts.all() if text.id != obj.id), None)


def _public(text: ImageText | None) -> ImageText | None:
    return text if text and text.status in ImageText.PUBLIC_STATUSES else None


def indexed_clauses(obj: ImageText) -> dict[ClauseKey, dict]:
    """The clauses *obj* puts in the index: all of a transcription's, and those of a
    translation that the image's public transcription does not have."""
    clauses = _by_type_ordinal(obj)
    if obj.type != ImageText.Type.TRANSLATION:
        return clauses
    transcribed = _by_type_ordinal(_public(_other_text(obj)))
    return {key: clause for key, clause in clauses.items() if key not in transcribed}


def build_clause_documents(obj: ImageText) -> list[dict]:
    """One document per clause *obj* owns; ``[]`` if there is none.

    ``content`` is the transcription, with the matching clause of a public
    translation in ``translation``; a clause that was only translated has its
    translation as ``content``. ``text_type`` lists the texts the clause is in.

    Much of the migrated corpus links a clause to its image region on only one
    side of the pair, so a clause without a region borrows the other text's. That
    is safe: across the MoA corpus 2089 of the 2090 clauses linked on both sides
    point at the same annotation. With no link on either side the clause is still
    indexed with a null ``annotation_id`` — its card falls back to the page scan.
    Dropping those empties the whole category on a corpus whose text-region links
    were never embedded.
    """
    clauses = indexed_clauses(obj)
    if not clauses:
        return []

    other = _other_text(obj)
    counterparts = _by_type_ordinal(other)
    other_is_public = _public(other) is not None
    annotation_coordinates = region_coordinates(obj)
    shared = text_context(obj)

    documents = []
    for idx, (key, clause) in enumerate(clauses.items()):
        counterpart = counterparts.get(key)
        translation = counterpart["content"] if counterpart and other_is_public else None
        annotation_id = clause["annotation_id"]
        if annotation_id is None and counterpart:
            annotation_id = counterpart["annotation_id"]
        doc = {
            **shared,
            "id": f"{obj.id}_{idx}",
            "clause_type": clause["type"],
            "content": clause["content"],
            "translation": translation,
            "text_type": [obj.type, other.type] if other and translation else [obj.type],
            "annotation_id": annotation_id,
            "annotation_coordinates": annotation_coordinates.get(annotation_id) if annotation_id else None,
        }
        documents.append(drop_none(doc, keep={"annotation_id", "annotation_coordinates"}))

    return documents
