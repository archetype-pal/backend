"""IIIF Presentation 3.0 manifest builder.

A derived view layer: builds a Manifest for an ItemPart with one Canvas per
ItemImage (painting annotation = the IIIF image) and, where the image has a
transcription/translation, a transcription AnnotationPage whose annotations are
anchored to image regions (the TEXT-typed Graphs the TEI references).

Canvas dimensions are resolved from the IIIF image info.json with a
per-process cache; resolution is injectable so it can be stubbed in tests and
falls back to a default when the image server is unreachable.
"""

from __future__ import annotations

from collections.abc import Callable
import re
from typing import Any

from apps.annotations.models import Graph
from apps.manuscripts.services.iiif import (
    get_iiif_region_from_geojson,
    resolve_dimensions_for,
    resolve_image_dimensions as resolve_dimensions,
)
from apps.manuscripts.services.rights import ImageRights, inherited_rights, resolve
from apps.manuscripts.services.tei import parse_graph_refs

from .annotation_body import ANNOTATION_MOTIVATIONS, annotation_body_items
from .content_search import search_service

PRESENTATION_CONTEXT = "http://iiif.io/api/presentation/3/context.json"

_CREATIVE_COMMONS_RE = re.compile(
    r"https?://(?:www\.)?creativecommons\.org/"
    r"((?:licenses|publicdomain)/[a-z+-]+/\d\.\d(?:/(?:[a-z]{2,3}|scotland)(?=[/?#]|$))?)",
    re.IGNORECASE,
)
_RIGHTS_STATEMENTS_RE = re.compile(
    r"https?://(?:www\.)?rightsstatements\.org/(?:vocab|page)/([\w-]+/\d\.\d)", re.IGNORECASE
)


def _licence_uri(address: str) -> str | None:
    """The URI both organisations define for the licence at *address*: http, and without the page's own ending.

    `rights` accepts nothing else, while people paste the page they read ("https://…/by/4.0/deed.en").
    """
    if match := _CREATIVE_COMMONS_RE.match(address):
        return f"http://creativecommons.org/{match[1].lower()}/"
    if match := _RIGHTS_STATEMENTS_RE.match(address):
        return f"http://rightsstatements.org/vocab/{match[1]}/"
    return None


def _rights_properties(rights: ImageRights) -> dict[str, Any]:
    """`requiredStatement`, which viewers must show, and `rights`, the licence a program can read.

    Both texts share one value: Mirador puts a label on the first value only.
    """
    text = " ".join(part for part in (rights.attribution, rights.rights_statement) if part)
    if not text:
        return {}
    properties: dict[str, Any] = {
        "requiredStatement": {
            "label": {"en": ["Copyright notice"], "fr": ["Mention de droits d'auteur"], "de": ["Urheberrechtshinweis"]},
            "value": {"none": [text]},
        }
    }
    if licence := _licence_uri(rights.rights_statement):
        properties["rights"] = licence
    return properties


def _canvas(
    image,
    *,
    base_url: str,
    texts: list,
    graph_lookup: dict,
    graphs: list,
    width: int,
    height: int,
    identifier: str | None,
) -> dict[str, Any]:
    canvas_id = f"{base_url}/api/v1/iiif/canvas/{image.id}"

    canvas: dict[str, Any] = {
        "id": canvas_id,
        "type": "Canvas",
        "label": {"none": [image.locus or f"Image {image.id}"]},
        "height": height,
        "width": width,
    }
    if image.attribution or image.rights_statement:
        canvas |= _rights_properties(resolve(image))
    if identifier:
        canvas["items"] = [
            {
                "id": f"{canvas_id}/page",
                "type": "AnnotationPage",
                "items": [
                    {
                        "id": f"{canvas_id}/painting",
                        "type": "Annotation",
                        "motivation": "painting",
                        # No `service` (IIIF Image API tile service) here, deliberately: SIPI
                        # reports non-power-of-two `scaleFactors` (e.g. [1, 2, 3]), and
                        # OpenSeadragon's tile-pyramid math (`Math.round(Math.log(maxScaleFactor)
                        # * Math.LOG2E)`, present in every 2.x-6.x release) assumes powers of
                        # two — with a factor of 3 it derives a `maxLevel` that doesn't match
                        # the real pyramid, so only a top-left fraction of the canvas ever gets
                        # tiled. Serving the single full/max image instead sacrifices deep-zoom
                        # tiling but always renders correctly; revisit once SIPI's tiling is
                        # reconfigured to emit power-of-two scale factors.
                        "body": {
                            "id": f"{identifier}/full/max/0/default.jpg",
                            "type": "Image",
                            "format": "image/jpeg",
                            "height": height,
                            "width": width,
                        },
                        "target": canvas_id,
                    }
                ],
            }
        ]

    annotation_pages = []
    supplement = _transcription_page(image, texts, graph_lookup, canvas_id, base_url, image_height=height)
    if supplement["items"]:
        annotation_pages.append(supplement)
    graph_page = _graph_annotation_page(image, graphs, canvas_id, base_url, image_height=height)
    if graph_page["items"]:
        annotation_pages.append(graph_page)
    if annotation_pages:
        canvas["annotations"] = annotation_pages
    return canvas


def _graph_annotation_page(image, graphs, canvas_id, base_url, *, image_height: int) -> dict[str, Any]:
    """AnnotationPage for a canvas's palaeographic (image-type) and editorial
    Graphs, reusing the same body/motivation mapping as the W3C converter
    (`graph_to_w3c`). TEXT-typed Graphs are excluded here: those already
    surface via `_transcription_page` when a TEI text references them."""
    items: list[dict[str, Any]] = []
    for graph in graphs:
        if graph.annotation_type == Graph.AnnotationType.TEXT:
            continue
        region = get_iiif_region_from_geojson(graph.annotation, image_height=image_height)
        doc: dict[str, Any] = {
            "id": f"{base_url}/api/v1/iiif/canvas/{image.id}/annotation/{graph.id}",
            "type": "Annotation",
            "motivation": ANNOTATION_MOTIVATIONS[graph.annotation_type],
            "target": f"{canvas_id}#xywh={region}",
        }
        body = annotation_body_items(graph, base_url=base_url)
        if body:
            doc["body"] = body[0] if len(body) == 1 else body
        items.append(doc)
    return {
        "id": f"{canvas_id}/graphs",
        "type": "AnnotationPage",
        "items": items,
    }


def _transcription_page(image, texts, graph_lookup, canvas_id, base_url, *, image_height: int) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for text in texts:
        for ref in parse_graph_refs(text.content or ""):
            for gid in ref.graph_ids:
                graph = graph_lookup.get(gid)
                if graph is None:
                    continue
                # image_height flips the legacy Y-up geometry into IIIF's
                # top-left origin; without it every region is mislocated.
                region = get_iiif_region_from_geojson(graph.annotation, image_height=image_height)
                body: dict[str, Any] = {
                    "type": "TextualBody",
                    "value": ref.text,
                    "format": "text/plain",
                }
                if text.language:
                    body["language"] = text.language
                items.append(
                    {
                        "id": f"{base_url}/api/v1/iiif/canvas/{image.id}/text/{text.id}/{gid}",
                        "type": "Annotation",
                        "motivation": "supplementing",
                        "body": body,
                        "target": f"{canvas_id}#xywh={region}",
                    }
                )
    return {
        "id": f"{canvas_id}/transcription",
        "type": "AnnotationPage",
        "items": items,
    }


def build_manifest(
    item_part,
    *,
    images: list,
    texts_by_image: dict,
    graph_lookup: dict,
    graphs_by_image: dict | None = None,
    base_url: str = "",
    dims: Callable[[str], tuple[int, int]] = resolve_dimensions,
) -> dict[str, Any]:
    label = item_part.display_label()

    graphs_by_image = graphs_by_image or {}
    canvases = []
    for image, (identifier, (width, height)) in zip(images, resolve_dimensions_for(images, dims), strict=True):
        canvases.append(
            _canvas(
                image,
                base_url=base_url,
                texts=texts_by_image.get(image.id, []),
                graph_lookup=graph_lookup,
                graphs=graphs_by_image.get(image.id, []),
                width=width,
                height=height,
                identifier=identifier,
            )
        )
    rights = _rights_properties(inherited_rights(item_part))
    licence = rights.get("rights")
    if licence and any(image.rights_statement and _licence_uri(image.rights_statement) != licence for image in images):
        # Here it would be read as every image's, so each image that shares it states it instead.
        del rights["rights"]
        for image, canvas in zip(images, canvases, strict=True):
            if not image.rights_statement:
                canvas["rights"] = licence
    return {
        "@context": PRESENTATION_CONTEXT,
        "id": f"{base_url}/api/v1/iiif/item-parts/{item_part.id}/manifest",
        "type": "Manifest",
        "label": {"none": [label]},
        **rights,
        "items": canvases,
        # Advertise search-within so IIIF clients (Mirador/UV) can query the
        # linked transcription regions of this manuscript part.
        "service": [search_service(item_part.id, base_url=base_url)],
    }
