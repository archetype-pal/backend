"""Search API against a live Meilisearch (skipped without one): what the index settings accept.

The HTTP contract itself is covered offline in `test_views_offline.py`; these pin
that the filters, sorts and date windows the views compile are ones Meilisearch
takes, on every index.
"""

import base64
import json
import math
from uuid import uuid4

from django.core.management import call_command
from meilisearch.errors import MeilisearchCommunicationError
import pytest
from rest_framework import status

from apps.annotations.models import Graph
from apps.annotations.tests.factories import GraphFactory
from apps.search.meilisearch.writer import MeilisearchIndexWriter
from apps.search.services import IndexingService, SearchService
from apps.search.types import IndexType, SearchQuery
from apps.vision.models import GlyphEmbedding
from apps.vision.services import glyph_search


@pytest.fixture(scope="session")
def _configured_search_indexes():
    """Create and configure the indexes once per session; it takes seconds and only touches Meilisearch."""
    try:
        call_command("setup_search_indexes")
    except MeilisearchCommunicationError:
        pytest.skip("Meilisearch is not available for search API integration tests.")


def _seed_documents(index_type: IndexType, documents: list[dict]) -> None:
    """Write documents straight into the live index and wait until they are searchable.

    Test-only: production writes go through the build-and-swap reindex or the
    fire-and-forget incremental sync, neither of which blocks on the task.
    """
    writer = MeilisearchIndexWriter()
    writer.ensure_index_and_settings(index_type)
    index = writer.client.index(writer._index_uid(index_type))
    task = index.update_documents(documents, primary_key=writer.PRIMARY_KEY)
    writer.client.wait_for_task(task.task_uid, timeout_in_ms=writer.TASK_TIMEOUT_MS)


@pytest.fixture
def meilisearch_indexes(db, _configured_search_indexes):
    """Ensure Meilisearch indexes exist and item-parts has one document for retrieve tests."""
    try:
        _seed_documents(
            IndexType.ITEM_PARTS,
            [{"id": 1, "shelfmark": "Test MS", "repository_name": "Test Repo", "repository_city": "City"}],
        )
    except MeilisearchCommunicationError:
        pytest.skip("Meilisearch is not available for search API integration tests.")


@pytest.mark.django_db
class TestSearchListAPI:
    """GET /api/v1/search/{index_type}/"""

    def test_list_valid_index_type_returns_200_and_shape(self, api_client, meilisearch_indexes):
        response = api_client.get("/api/v1/search/item-parts/")
        assert response.status_code == status.HTTP_200_OK
        assert "results" in response.data
        assert "total" in response.data
        assert "limit" in response.data
        assert "offset" in response.data
        assert isinstance(response.data["results"], list)
        assert isinstance(response.data["total"], int)
        assert isinstance(response.data["limit"], int)
        assert isinstance(response.data["offset"], int)

    def test_list_accepts_limit_offset_ordering(self, api_client, meilisearch_indexes):
        response = api_client.get(
            "/api/v1/search/item-parts/",
            {"limit": 5, "offset": 0, "ordering": "-shelfmark"},
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["limit"] == 5
        assert response.data["offset"] == 0

    def test_graphs_sort_by_their_hands_date(self, api_client, meilisearch_indexes):
        _seed_documents(
            IndexType.GRAPHS,
            # A graphs index takes no document that does not say it has no vector.
            [
                {"id": 900101, "hand_date_min": 1190, "_vectors": {"glyph": None}},
                {"id": 900102, "hand_date_min": 1110, "_vectors": {"glyph": None}},
            ],
        )

        response = api_client.get(
            "/api/v1/search/graphs/",
            {"ordering": "hand_date_min", "hand_date_min__min": 1110, "hand_date_min__max": 1190},
        )

        assert response.status_code == status.HTTP_200_OK
        ids = [hit["id"] for hit in response.data["results"] if hit["id"] in {900101, 900102}]
        assert ids == [900102, 900101]

    def test_hands_sort_by_their_manuscripts_date(self, api_client, meilisearch_indexes):
        _seed_documents(
            IndexType.HANDS,
            [{"id": 900201, "manuscript_date_min": 1190}, {"id": 900202, "manuscript_date_min": 1110}],
        )

        response = api_client.get(
            "/api/v1/search/hands/",
            {"ordering": "manuscript_date_min", "manuscript_date_min__min": 1110, "manuscript_date_min__max": 1190},
        )

        assert response.status_code == status.HTTP_200_OK
        ids = [hit["id"] for hit in response.data["results"] if hit["id"] in {900201, 900202}]
        assert ids == [900202, 900201]

    def test_list_accepts_selected_facets(self, api_client, meilisearch_indexes):
        response = api_client.get(
            "/api/v1/search/item-parts/",
            {"selected_facets": "type:charter"},
        )
        assert response.status_code == status.HTTP_200_OK

    def test_list_accepts_selected_facets_with_exact_suffix(self, api_client, meilisearch_indexes):
        response = api_client.get(
            "/api/v1/search/item-parts/",
            {"selected_facets": "image_availability_exact:With images"},
        )
        assert response.status_code == status.HTTP_200_OK

    def test_list_accepts_an_offset_past_the_last_hit(self, api_client, meilisearch_indexes):
        response = api_client.get("/api/v1/search/item-parts/", {"offset": str(2**64)})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []

    def test_list_accepts_a_filter_value_ending_in_a_backslash(self, api_client, meilisearch_indexes):
        response = api_client.get("/api/v1/search/scribes/", {"name": "foo\\"})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []

    def test_list_all_index_types_return_200(self, api_client, meilisearch_indexes):
        for segment in ["item-parts", "item-images", "scribes", "hands", "graphs"]:
            response = api_client.get(f"/api/v1/search/{segment}/")
            assert response.status_code == status.HTTP_200_OK, f"Failed for {segment}"

    def test_list_date_range_is_accepted_on_every_index_type(self, api_client, meilisearch_indexes):
        # Indexes without date fields ignore the range rather than erroring.
        second_date = {"hands": "manuscript_date", "graphs": "hand_date"}
        for segment in ["item-parts", "item-images", "scribes", "hands", "graphs"]:
            params = {"min_date": 1100, "max_date": 1200}
            if field := second_date.get(segment):
                params |= {f"{field}__min_date": 1100, f"{field}__max_date": 1200}
            response = api_client.get(f"/api/v1/search/{segment}/", params)
            assert response.status_code == status.HTTP_200_OK, f"Failed for {segment}"

    def test_the_date_window_keeps_records_whose_years_overlap_it(self, api_client, meilisearch_indexes):
        _seed_documents(
            IndexType.ITEM_PARTS,
            [
                {"id": 900001, "shelfmark": "Overlapping MS", "date_min": 1182, "date_max": 1232},
                {"id": 900002, "shelfmark": "Earlier MS", "date_min": 1100, "date_max": 1150},
                {"id": 900003, "shelfmark": "Upper edge MS", "date_min": 1240, "date_max": 1270},
                {"id": 900004, "shelfmark": "Later MS", "date_min": 1260, "date_max": 1300},
                {"id": 900005, "shelfmark": "Enclosing MS", "date_min": 1100, "date_max": 1300},
                {"id": 900006, "shelfmark": "Inside MS", "date_min": 1205, "date_max": 1230},
            ],
        )

        response = api_client.get("/api/v1/search/item-parts/", {"min_date": 1200, "max_date": 1250})

        assert response.status_code == status.HTTP_200_OK
        ids = {hit["id"] for hit in response.data["results"]}
        assert {900001, 900003, 900005} <= ids
        assert 900002 not in ids
        assert 900004 not in ids

        response = api_client.get(
            "/api/v1/search/item-parts/",
            {"min_date": 1200, "max_date": 1250, "at_most_or_least": "at most", "date_diff": 40},
        )

        # "At most" still keeps only records dated inside the first 40 years of the window.
        ids = {hit["id"] for hit in response.data["results"]}
        assert 900006 in ids
        assert not {900001, 900003, 900005} & ids


@pytest.mark.django_db
class TestSearchFacetsAPI:
    """GET /api/v1/search/{index_type}/facets/"""

    def test_facets_returns_200_and_shape(self, api_client, meilisearch_indexes):
        response = api_client.get("/api/v1/search/item-parts/facets/")
        assert response.status_code == status.HTTP_200_OK
        assert "facetDistribution" in response.data
        assert "results" in response.data
        assert "total" in response.data
        assert "limit" in response.data
        assert "offset" in response.data
        assert "next" in response.data
        assert "previous" in response.data
        assert "ordering" in response.data
        assert isinstance(response.data["facetDistribution"], dict)
        assert isinstance(response.data["results"], list)
        assert isinstance(response.data["ordering"], dict)
        assert "current" in response.data["ordering"]
        assert "options" in response.data["ordering"]

    def test_the_date_facet_counts_every_year_of_more_than_a_hundred(self, api_client, meilisearch_indexes):
        years = range(1100, 1250)
        _seed_documents(
            IndexType.ITEM_IMAGES,
            [{"id": 910000 + year, "date_min": year, "date_max": year} for year in years],
        )

        response = api_client.get("/api/v1/search/item-images/facets/", {"facets": "date_min"})

        assert response.status_code == status.HTTP_200_OK
        assert {str(year) for year in years} <= set(response.data["facetDistribution"]["date_min"])

    def test_facets_accepts_query_params(self, api_client, meilisearch_indexes):
        response = api_client.get(
            "/api/v1/search/item-parts/facets/",
            {"limit": 10, "offset": 0, "ordering": "id"},
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["limit"] == 10
        assert response.data["offset"] == 0


@pytest.mark.django_db
class TestSearchRetrieveAPI:
    """GET /api/v1/search/{index_type}/{id}/"""

    def test_retrieve_not_found_returns_404(self, api_client, meilisearch_indexes):
        response = api_client.get("/api/v1/search/item-parts/99999/")
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.data

    def test_retrieve_returns_200_when_document_exists(self, api_client, meilisearch_indexes):
        response = api_client.get("/api/v1/search/item-parts/1/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == 1
        assert "shelfmark" in response.data


@pytest.fixture
def glyph_index(settings, db):
    """A graphs index of this test's own: its vectors cannot meet another test's documents."""
    settings.MEILISEARCH_INDEX_PREFIX = f"{settings.MEILISEARCH_INDEX_PREFIX}similar_{uuid4().hex[:8]}_"
    writer = MeilisearchIndexWriter()
    try:
        writer.client.health()
    except MeilisearchCommunicationError:
        pytest.skip("Meilisearch is not available for search API integration tests.")
    yield writer
    writer._drop_index_if_exists(writer._index_uid(IndexType.GRAPHS))
    writer.drop_build_index(IndexType.GRAPHS)


def _glyph_at(degrees: float) -> Graph:
    """A glyph whose every part points `degrees` round a plane: two glyphs' similarity is the cosine between them."""
    graph = GraphFactory()
    for part in glyph_search.PARTS:
        vector = [0.0] * part.dimensions
        vector[0], vector[1] = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
        GlyphEmbedding.objects.create(
            graph=graph,
            encoder=part.encoder,
            model_name=part.encoder,
            model_version=part.model_version,
            dimensions=part.dimensions,
            vector=GlyphEmbedding.pack(vector),
            crop_digest=GlyphEmbedding.crop_digest_for(graph),
        )
    return graph


@pytest.mark.django_db
class TestSimilarAPI:
    """GET /api/v1/search/graphs/{id}/similar/, on vectors Meilisearch holds."""

    def test_a_graphs_index_written_before_vectors_takes_them_at_its_next_reindex(self, api_client, glyph_index):
        writer = glyph_index
        uid = writer._index_uid(IndexType.GRAPHS)
        writer.client.wait_for_task(writer.client.create_index(uid, {"primaryKey": "id"}).task_uid)
        index = writer.client.index(uid)
        writer.client.wait_for_task(index.add_documents([{"id": 999, "shelfmark": "Old"}]).task_uid)

        IndexingService(writer=writer).setup_index(IndexType.GRAPHS)

        assert not index.get_embedders()
        assert api_client.get("/api/v1/search/graphs/").status_code == status.HTTP_200_OK

        first, near, far, across = _glyph_at(0), _glyph_at(10), _glyph_at(60), _glyph_at(90)
        region = GraphFactory(annotation_type=Graph.AnnotationType.TEXT, allograph=None)
        IndexingService(writer=writer).reindex(IndexType.GRAPHS)

        response = api_client.get(f"/api/v1/search/graphs/{first.pk}/similar/")
        assert response.status_code == status.HTTP_200_OK
        hits = response.data["results"]
        assert [hit["id"] for hit in hits] == [near.pk, far.pk, across.pk]
        # The text region and the document from before vectors are not counted.
        assert response.data["total"] == 3
        assert [hit["_rankingScore"] for hit in hits] == pytest.approx(
            [(1 + math.cos(math.radians(degrees))) / 2 for degrees in (10, 60, 90)], abs=1e-3
        )
        assert "_vectors" not in hits[0]

        response = api_client.get(f"/api/v1/search/graphs/{first.pk}/similar/", {"id__not": near.pk, "limit": 1})
        assert [hit["id"] for hit in response.data["results"]] == [far.pk]

        assert api_client.get(f"/api/v1/search/graphs/{region.pk}/similar/").status_code == status.HTTP_404_NOT_FOUND
        assert "_vectors" not in api_client.get(f"/api/v1/search/graphs/{first.pk}/").data


@pytest.mark.django_db
def test_a_chosen_sort_holds_when_there_is_a_keyword(api_client, meilisearch_indexes):
    # The later one matches better: its words stand together.
    _seed_documents(
        IndexType.TEXTS,
        [
            {"id": 900001, "content": "rex Zalexander", "date_min": 1231, "date_max": 1231},
            {"id": 900002, "content": "rex Scottorum dominus noster Zalexander", "date_min": 1113, "date_max": 1113},
        ],
    )

    def ids(**params):
        response = api_client.get("/api/v1/search/texts/", {"q": "rex Zalexander", **params})
        return [row["id"] for row in response.data["results"] if row["id"] > 900000]

    assert ids() == [900001, 900002]
    assert ids(ordering="date_min") == [900002, 900001]


@pytest.mark.django_db
def test_query_builder_conditions_select_the_right_records(api_client, meilisearch_indexes):
    long_text = "word " * 200
    _seed_documents(
        IndexType.ITEM_PARTS,
        [
            {"id": 910001, "format": "90mm wide", "repository_name": "Zurich", "description": f"{long_text}granted"},
            {"id": 910002, "format": "", "repository_name": "Zug", "description": "sealed"},
            {"id": 910003, "repository_name": "Bern", "description": "granted and sealed"},
        ],
    )

    def ids(*conditions, op="AND"):
        items = [{"t": "cond", "field": field, "op": name, "value": value} for field, name, value in conditions]
        tree = json.dumps({"t": "group", "op": op, "items": items}).encode()
        params = {"qb": base64.urlsafe_b64encode(tree).decode().rstrip("="), "limit": 1000}
        response = api_client.get("/api/v1/search/item-parts/", params)
        return {row["id"] for row in response.data["results"] if row["id"] > 910000}

    assert ids(("format", "is_empty", "")) == {910002, 910003}
    assert ids(("format", "is_not_empty", "")) == {910001}
    assert ids(("repository_name", "starts_with", "zu")) == {910001, 910002}
    # Past the 468 bytes that Meilisearch's own CONTAINS filter reads.
    assert ids(("description", "contains", "granted")) == {910001, 910003}
    by_id = SearchQuery(q="granted", attributes_to_retrieve=["id"], highlight=False)
    assert all(hit.keys() == {"id"} for hit in SearchService().search(IndexType.ITEM_PARTS, by_id).hits)
    assert ids(("description", "contains", "granted"), ("description", "contains", "sealed")) == {910003}
    assert ids(("description", "contains", "granted"), ("repository_name", "is", "Zug"), op="OR") == {
        910001,
        910002,
        910003,
    }
