from dataclasses import replace
import logging
from typing import Any

from meilisearch.errors import MeilisearchApiError

from apps.search.meilisearch.client import MEILI_UNAVAILABLE, MeilisearchAdapter
from apps.search.meilisearch.filters import build_meilisearch_filter
from apps.search.registry import get_registration
from apps.search.types import FacetResult, IndexType, SearchQuery, SearchResult

logger = logging.getLogger(__name__)

# Sentinel tags wrapping matched terms in Meilisearch `_formatted` output. The
# frontend swaps these for <mark>; kept as opaque tokens (not real HTML) so the
# markup survives transport without being sanitised away.
HIGHLIGHT_PRE_TAG = "__hl_start__"
HIGHLIGHT_POST_TAG = "__hl_end__"


class MeilisearchIndexReader(MeilisearchAdapter):
    def _build_search_params(
        self,
        index_type: IndexType,
        search_query: SearchQuery,
        facet_attributes: list[str] | None = None,
    ) -> tuple[str, str, dict[str, Any]]:
        uid = self._index_uid(index_type)

        registration = get_registration(index_type)
        filter_expr = build_meilisearch_filter(search_query.filter_spec)
        # The query keeps the public attribute (`shelfmark`); the index sorts on its
        # alias (`shelfmark_sort`, the natural-order key) where the registry names one.
        sort_spec = search_query.sort_spec
        sort_list = None
        if sort_spec:
            attributes = [sort_spec.attribute, *registration.sort_tiebreakers.get(sort_spec.attribute, [])]
            sort_list = [str(replace(sort_spec, attribute=registration.sort_attribute(a))) for a in attributes]

        # `contains` / `starts_with` have no Meilisearch filter form: they become
        # extra query terms, restricted to the attribute they name.
        spec = search_query.filter_spec
        searchable = set(registration.searchable_attributes)
        attrs_to_search = list(search_query.attributes_to_search_on)
        q_parts = [(search_query.q or "").strip()]
        for field, value in {**spec.contains, **spec.starts_with}.items():
            if value and field in searchable:
                q_parts.append(value)
                if field not in attrs_to_search:
                    attrs_to_search.append(field)
        q_text = " ".join(part for part in q_parts if part)

        optional: dict[str, Any] = {
            "filter": filter_expr,
            "sort": sort_list,
            "facets": facet_attributes,
            "matchingStrategy": search_query.matching_strategy,
            "attributesToSearchOn": attrs_to_search,
            "attributesToRetrieve": search_query.attributes_to_retrieve,
            "attributesToCrop": search_query.attributes_to_crop,
            "cropLength": search_query.crop_length if search_query.attributes_to_crop else None,
        }
        options: dict[str, Any] = {
            "limit": search_query.limit,
            "offset": search_query.offset,
            **{key: value for key, value in optional.items() if value},
        }
        if search_query.highlight:
            # Only a searchable attribute can hold a match, so only those are
            # highlighted; `_formatted` is pruned to the same set on the way out.
            options["attributesToHighlight"] = self._formatted_attributes(index_type, search_query)
            options["highlightPreTag"] = HIGHLIGHT_PRE_TAG
            options["highlightPostTag"] = HIGHLIGHT_POST_TAG
        return uid, q_text, options

    @staticmethod
    def _formatted_attributes(index_type: IndexType, search_query: SearchQuery) -> list[str]:
        """The attributes a hit's `_formatted` copy is kept for: the searchable ones, plus any cropped one."""
        searchable = get_registration(index_type).searchable_attributes
        return list(dict.fromkeys([*searchable, *search_query.attributes_to_crop]))

    def _to_search_result(self, index_type: IndexType, body: dict[str, Any], search_query: SearchQuery) -> SearchResult:
        hits = body.get("hits", [])
        if not isinstance(hits, list):
            hits = []
        # Meilisearch returns `_formatted` for every retrieved attribute, highlighted or not,
        # so a text hit carried its whole transcription twice and every hit its coordinates
        # twice. Keep only the entries that can differ from the raw value.
        keep = set(self._formatted_attributes(index_type, search_query))
        for hit in hits:
            formatted = hit.get("_formatted") if isinstance(hit, dict) else None
            if isinstance(formatted, dict):
                hit["_formatted"] = {key: value for key, value in formatted.items() if key in keep}
        total = body.get("estimatedTotalHits", body.get("totalHits", len(hits)))
        limit = body.get("limit", search_query.limit)
        offset = body.get("offset", search_query.offset)
        return SearchResult(hits=hits, total=total, limit=limit, offset=offset)

    def search(
        self,
        index_type: IndexType,
        search_query: SearchQuery,
        facet_attributes: list[str] | None = None,
    ) -> tuple[SearchResult, FacetResult | None]:
        uid, q_text, opt_params = self._build_search_params(index_type, search_query, facet_attributes)
        index = self.client.index(uid)
        body: dict[str, Any] = index.search(q_text, opt_params)

        search_result = self._to_search_result(index_type, body, search_query)

        facet_result = None
        if facet_attributes:
            facet_result = FacetResult(
                facet_distribution=body.get("facetDistribution", {}),
                facet_stats=body.get("facetStats", {}),
            )

        return search_result, facet_result

    def multi_search(self, specs: list[tuple[IndexType, SearchQuery]]) -> list[tuple[IndexType, SearchResult]]:
        """Run several index searches in ONE Meilisearch round-trip (federated).

        Returns (index_type, SearchResult) pairs in the same order as `specs`.
        """
        if not specs:
            return []
        queries: list[dict[str, Any]] = []
        for index_type, search_query in specs:
            uid, q_text, opt_params = self._build_search_params(index_type, search_query)
            queries.append({"indexUid": uid, "q": q_text, **opt_params})

        body: dict[str, Any] = self.client.multi_search(queries)
        raw_results = body.get("results", []) if isinstance(body, dict) else []
        out: list[tuple[IndexType, SearchResult]] = []
        for (index_type, search_query), result_body in zip(specs, raw_results, strict=False):
            out.append((index_type, self._to_search_result(index_type, result_body, search_query)))
        return out

    def similar(self, index_type: IndexType, document_id: int | str, search_query: SearchQuery) -> SearchResult:
        """The documents whose vectors lie nearest this one's, nearest first, without it.

        Takes the query's filters, page and fields; its text and ordering do
        not apply. Each hit's `_rankingScore` is (1 + cosine) / 2, so 1 is the
        same vector and 0.5 an unrelated one.
        """
        vector_search = get_registration(index_type).vector_search
        if vector_search is None:
            raise ValueError(f"The {index_type.segment} index has no vectors to search by.")
        params: dict[str, Any] = {
            "id": str(document_id),
            "embedder": vector_search.embedder,
            "limit": search_query.limit,
            "offset": search_query.offset,
            "showRankingScore": True,
        }
        # Meilisearch returns only documents with a vector but counts every document the
        # filter lets through, so without this the total would run pages past the last hit.
        conditions = [f"{vector_search.flag} = true"]
        if filter_expr := build_meilisearch_filter(search_query.filter_spec):
            conditions.append(f"({filter_expr})")
        params["filter"] = " AND ".join(conditions)
        if search_query.attributes_to_retrieve:
            params["attributesToRetrieve"] = search_query.attributes_to_retrieve
        body: dict[str, Any] = self.client.index(self._index_uid(index_type)).get_similar_documents(params)
        hits = body.get("hits", [])
        return SearchResult(
            hits=hits if isinstance(hits, list) else [],
            total=body.get("estimatedTotalHits", len(hits)),
            limit=body.get("limit", search_query.limit),
            offset=body.get("offset", search_query.offset),
        )

    def get_document_by_id(self, index_type: IndexType, document_id: int | str) -> dict | None:
        uid = self._index_uid(index_type)
        try:
            index = self.client.index(uid)
            doc = index.get_document(str(document_id))
            return dict(doc) if not isinstance(doc, dict) else doc
        except (MeilisearchApiError, *MEILI_UNAVAILABLE) as e:
            logger.debug("Meilisearch get_document failed for %s doc %s: %s", uid, document_id, e)
            return None
        except Exception:
            logger.exception("Unexpected error in get_document_by_id for %s doc %s", uid, document_id)
            raise
