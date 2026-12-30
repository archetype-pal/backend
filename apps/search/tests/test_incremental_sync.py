from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.db import transaction
from meilisearch.errors import MeilisearchApiError, MeilisearchCommunicationError, MeilisearchError
import pytest

from apps.annotations.models import Graph
from apps.manuscripts.tests.factories import ItemImageFactory, text_region
from apps.scribes.tests.factories import HandFactory
from apps.search.meilisearch.reader import MeilisearchIndexReader
from apps.search.meilisearch.writer import MeilisearchIndexWriter
from apps.search.registry import get_registration
from apps.search.services import IndexingService
from apps.search.tests.meili_errors import api_error
from apps.search.types import IndexType


class TestMeilisearchIndexWriterIncremental:
    def test_documents_are_replaced_and_deleted_by_string_id_and_empty_lists_are_no_ops(self, mock_writer):
        writer = mock_writer
        mock_index = writer._client.index.return_value
        docs = [{"id": 1, "name": "foo"}, {"id": 2, "name": "bar"}]

        writer.update_documents(IndexType.GRAPHS, docs)
        writer.delete_documents(IndexType.GRAPHS, [1, 2])
        mock_index.add_documents.assert_called_once_with(docs, primary_key="id")
        mock_index.delete_documents.assert_called_once_with(["1", "2"])

        writer._client.reset_mock()
        writer.update_documents(IndexType.GRAPHS, [])
        writer.delete_documents(IndexType.GRAPHS, [])
        writer._client.index.assert_not_called()


@pytest.mark.django_db
class TestIndexingServiceIncremental:
    def test_sync_rebuilds_the_rows_it_finds_and_deletes_the_ids_it_does_not(self):
        from apps.annotations.tests.factories import GraphComponentFactory
        from apps.manuscripts.tests.factories import ItemImageFactory

        kept, trashed_later = ItemImageFactory(locus="face"), ItemImageFactory()
        GraphComponentFactory(graph__item_image=kept)
        writer = MagicMock()

        indexed = IndexingService(writer=writer).update_documents_by_ids(
            IndexType.ITEM_IMAGES, [kept.pk, trashed_later.pk, 999_999]
        )

        assert indexed == 2
        (index_type, docs), _ = writer.update_documents.call_args
        assert index_type == IndexType.ITEM_IMAGES
        assert [doc["id"] for doc in docs] == [kept.pk, trashed_later.pk]
        assert docs[0]["number_of_annotations"] == 1
        writer.delete_documents.assert_called_once_with(IndexType.ITEM_IMAGES, [999_999])


@pytest.fixture
def enqueued(monkeypatch) -> list[tuple[str, list[int]]]:
    """Records `(segment, pks)` instead of queueing Celery tasks."""
    calls: list[tuple[str, list[int]]] = []
    monkeypatch.setattr(
        "apps.search.signals.sync_search_documents.delay",
        lambda segment, pks: calls.append((segment, sorted(pks))),
    )
    return calls


@pytest.fixture
def deleted(monkeypatch) -> list[tuple[str, list[int]]]:
    calls: list[tuple[str, list[int]]] = []
    monkeypatch.setattr(
        "apps.search.signals.delete_search_documents.delay",
        lambda segment, pks: calls.append((segment, sorted(pks))),
    )
    return calls


@pytest.mark.django_db
class TestSearchVectorSync:
    def test_new_search_vectors_rebuild_their_graphs_once_committed(
        self, settings, enqueued, django_capture_on_commit_callbacks
    ):
        from apps.vision.models import GlyphEmbedding
        from apps.vision.services.glyph_search import search_vectors_changed

        settings.SEARCH_AUTO_SYNC = True
        with django_capture_on_commit_callbacks() as callbacks:
            search_vectors_changed.send(sender=GlyphEmbedding, graph_ids=[3, 1])
            assert enqueued == []
        for callback in callbacks:
            callback()

        assert enqueued == [("graphs", [1, 3])]


@pytest.mark.django_db
class TestGraphSync:
    """Graph and GraphComponent writes, which coalesce per transaction (one graph
    save fans out into several component writes in the same request)."""

    @pytest.fixture(autouse=True)
    def _auto_sync(self, settings):
        settings.SEARCH_AUTO_SYNC = True

    @pytest.fixture
    def graph(self):
        """A graph whose set-up writes are behind us: the test transaction never commits,
        so the per-transaction coalescing set (cleared by `request_finished` in
        production) is reset by hand once the fixture rows exist."""
        from apps.annotations.tests.factories import GraphFactory
        from apps.search import signals

        graph = GraphFactory()
        signals._pending_graph_syncs.ids = None
        return graph

    def test_a_graph_write_syncs_the_graph_and_its_image(self, graph, enqueued, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            graph.save()

        assert sorted(enqueued) == [("graphs", [graph.pk]), ("item-images", [graph.item_image_id])]

    def test_a_graph_and_its_components_written_together_sync_once(
        self, graph, enqueued, django_capture_on_commit_callbacks
    ):
        from apps.annotations.tests.factories import GraphComponentFactory
        from apps.symbols_structure.tests.factories import ComponentFactory

        components = ComponentFactory.create_batch(2)
        with django_capture_on_commit_callbacks(execute=True), transaction.atomic():
            graph.save()
            for component in components:
                GraphComponentFactory(graph=graph, component=component)

        assert enqueued.count(("graphs", [graph.pk])) == 1

    def test_a_component_write_on_its_own_syncs_the_parent_graph(
        self, graph, enqueued, django_capture_on_commit_callbacks
    ):
        from apps.annotations.tests.factories import GraphComponentFactory

        with django_capture_on_commit_callbacks(execute=True):
            component = GraphComponentFactory(graph=graph)
        assert ("graphs", [graph.pk]) in enqueued

        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            component.delete()
        assert ("graphs", [graph.pk]) in enqueued

    def test_trashing_or_deleting_a_graph_removes_it_and_syncs_its_image(
        self, graph, enqueued, deleted, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            graph.soft_delete()
        assert deleted == [("graphs", [graph.pk])]
        assert ("item-images", [graph.item_image_id]) in enqueued

        pk = graph.pk
        with django_capture_on_commit_callbacks(execute=True):
            graph.delete()
        assert ("graphs", [pk]) in deleted

    def test_the_same_graph_saved_again_in_a_later_transaction_syncs_again(
        self, graph, enqueued, django_capture_on_commit_callbacks
    ):
        """A Celery worker or management command revisits a graph on the same
        thread with no request_finished in between: the per-transaction
        coalescing must not lock the id out for good."""
        with django_capture_on_commit_callbacks(execute=True):
            graph.save()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            graph.save()

        assert ("graphs", [graph.pk]) in enqueued

    def test_the_kill_switch_stops_every_path(
        self, settings, graph, enqueued, deleted, django_capture_on_commit_callbacks
    ):
        from apps.manuscripts.tests.factories import MsDescAreaFactory

        settings.SEARCH_AUTO_SYNC = False
        with django_capture_on_commit_callbacks(execute=True):
            graph.save()
            MsDescAreaFactory()
            graph.soft_delete()

        assert enqueued == [] and deleted == []


class TestDeleteDocumentsByFilter:
    def test_passes_the_filter_to_the_sdk(self, mock_writer):
        writer = mock_writer

        writer.delete_documents_by_filter(IndexType.CLAUSES, "image_text IN [1, 2]")

        writer._client.index.return_value.delete_documents.assert_called_once_with(filter="image_text IN [1, 2]")

    def test_empty_filter_is_a_no_op(self, mock_writer):
        writer = mock_writer

        writer.delete_documents_by_filter(IndexType.CLAUSES, "")

        writer._client.index.assert_not_called()

    def test_a_failed_delete_task_raises_rather_than_passing_silently(self):
        """Meilisearch accepts a filter naming a non-filterable attribute and
        then fails the task asynchronously, so without waiting nothing reports it.
        """
        writer = MeilisearchIndexWriter()
        writer._client = MagicMock()
        writer._client.wait_for_task.return_value = SimpleNamespace(
            status="failed", error={"code": "invalid_document_filter"}
        )

        with pytest.raises(MeilisearchError):
            writer.delete_documents_by_filter(IndexType.CLAUSES, "image_text IN [1]")

    def test_other_api_errors_propagate(self, mock_writer):
        writer = mock_writer
        writer._client.index.return_value.delete_documents.side_effect = api_error("internal")

        with pytest.raises(MeilisearchApiError):
            writer.delete_documents_by_filter(IndexType.CLAUSES, "image_text IN [1]")


@pytest.mark.django_db
class TestFanOutIndexSync:
    """Indexes whose document ids are derived from the row (`42_0`)."""

    def test_documents_are_replaced_by_parent_filter_not_by_pk(self):
        from apps.manuscripts.tests.factories import ImageTextFactory

        content = '<p><seg type="address">A</seg><seg type="salutation">B</seg></p>'
        text = ImageTextFactory(status="Live", content=content)
        writer = MagicMock()

        IndexingService(writer=writer).update_documents_by_ids(IndexType.CLAUSES, [text.pk, 999_999])

        expected_filter = f"image_text IN [{text.pk}, 999999]"
        writer.delete_documents_by_filter.assert_called_once_with(IndexType.CLAUSES, expected_filter)
        (index_type, docs), _ = writer.update_documents.call_args
        assert [doc["id"] for doc in docs] == [f"{text.pk}_0", f"{text.pk}_1"]
        # Row 999999 produced no documents, but deleting it by pk could never have
        # matched `999999_0` anyway — the filter above is what removed them.
        writer.delete_documents.assert_not_called()

    def test_a_builder_error_leaves_the_existing_documents_alone(self, monkeypatch):
        """Documents are built before anything is deleted. The other order would
        let a malformed row destroy its documents with nothing to put back, and
        the task only autoretries Meilisearch communication errors.
        """
        from apps.manuscripts.tests.factories import ImageTextFactory

        text = ImageTextFactory(status="Live", content="<p><seg>A</seg></p>")
        writer = MagicMock()

        def boom(obj):
            raise ValueError("malformed TEI")

        broken = replace(get_registration(IndexType.CLAUSES), builder=boom)
        monkeypatch.setattr("apps.search.services.get_registration", lambda index_type: broken)

        with pytest.raises(ValueError):
            IndexingService(writer=writer).update_documents_by_ids(IndexType.CLAUSES, [text.pk])

        writer.delete_documents_by_filter.assert_not_called()


class TestChunkedEnqueue:
    @pytest.fixture(autouse=True)
    def _auto_sync(self, settings):
        settings.SEARCH_AUTO_SYNC = True

    def test_large_id_sets_are_split_into_chunks(self, monkeypatch):
        from apps.search.signals import SYNC_CHUNK_SIZE, _enqueue

        calls: list[tuple[str, list[int]]] = []
        monkeypatch.setattr(
            "apps.search.signals.sync_search_documents.delay", lambda segment, pks: calls.append((segment, pks))
        )

        _enqueue(IndexType.GRAPHS, range(SYNC_CHUNK_SIZE + 3))

        assert [len(pks) for _, pks in calls] == [SYNC_CHUNK_SIZE, 3]
        assert {segment for segment, _ in calls} == {"graphs"}


@pytest.mark.django_db
class TestDependencyDrivenSync:
    """Models wired through `dependencies.DEPENDENCIES`, driven by real writes.

    Rows a test does not want counted are created outside the capture block,
    since creating one is itself a write.
    """

    @pytest.fixture(autouse=True)
    def _auto_sync(self, settings):
        settings.SEARCH_AUTO_SYNC = True

    def test_new_image_syncs_itself_and_its_manuscript(self, enqueued, django_capture_on_commit_callbacks):
        from apps.manuscripts.tests.factories import ItemImageFactory, ItemPartFactory

        part = ItemPartFactory()
        with django_capture_on_commit_callbacks(execute=True):
            image = ItemImageFactory(item_part=part)

        assert ("item-images", [image.pk]) in enqueued
        # The manuscript card counts its images, so it changed too.
        assert ("item-parts", [part.pk]) in enqueued

    def test_moving_an_image_syncs_both_manuscripts(self, enqueued, django_capture_on_commit_callbacks):
        from apps.manuscripts.tests.factories import ItemImageFactory, ItemPartFactory

        image = ItemImageFactory()
        old_part_id = image.item_part_id
        new_part = ItemPartFactory()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            image.item_part = new_part
            image.save()

        assert ("item-parts", [old_part_id]) in enqueued
        assert ("item-parts", [new_part.pk]) in enqueued

    def test_editing_an_image_syncs_the_graphs_and_texts_that_copy_its_locus(
        self, enqueued, django_capture_on_commit_callbacks
    ):
        from apps.annotations.tests.factories import GraphFactory
        from apps.manuscripts.tests.factories import ImageTextFactory, ItemImageFactory

        image = ItemImageFactory()
        graph = GraphFactory(item_image=image)
        text = ImageTextFactory(item_image=image)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            image.locus = "f.2r"
            image.save(update_fields=["locus"])

        assert ("graphs", [graph.pk]) in enqueued
        assert ("texts", [text.pk]) in enqueued

    def test_saving_a_text_syncs_all_four_text_indexes(self, enqueued, django_capture_on_commit_callbacks):
        """Any save, a Draft-to-Live publish included, reaches search without a reindex."""
        from apps.manuscripts.tests.factories import ImageTextFactory

        text = ImageTextFactory()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            text.content = "<p>edited</p>"
            text.save(update_fields=["content"])

        for segment in ("texts", "people", "places"):
            assert (segment, [text.pk]) in enqueued
        assert any(segment == "clauses" for segment, _ in enqueued)

    def test_clause_sync_covers_the_other_text_on_the_same_image(self, enqueued, django_capture_on_commit_callbacks):
        """A clause document carries both of the image's texts, so editing one side rebuilds both."""
        from apps.manuscripts.models import ImageText
        from apps.manuscripts.tests.factories import ImageTextFactory, ItemImageFactory

        image = ItemImageFactory()
        transcription = ImageTextFactory(item_image=image, type=ImageText.Type.TRANSCRIPTION)
        translation = ImageTextFactory(item_image=image, type=ImageText.Type.TRANSLATION)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            transcription.content = "<p>edited</p>"
            transcription.save(update_fields=["content"])

        clause_calls = [pks for segment, pks in enqueued if segment == "clauses"]
        assert clause_calls == [sorted([transcription.pk, translation.pk])]

    def test_renaming_a_hand_syncs_the_graphs_that_copy_its_name(self, enqueued, django_capture_on_commit_callbacks):
        from apps.annotations.tests.factories import GraphFactory
        from apps.scribes.tests.factories import HandFactory

        hand = HandFactory()
        graph = GraphFactory(hand=hand)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            hand.name = "Main Hand (revised)"
            hand.save(update_fields=["name"])

        assert ("hands", [hand.pk]) in enqueued
        assert ("graphs", [graph.pk]) in enqueued

    def test_correcting_a_hands_date_syncs_the_graphs_that_copy_it(self, enqueued, django_capture_on_commit_callbacks):
        from apps.annotations.tests.factories import GraphFactory
        from apps.scribes.tests.factories import HandFactory

        hand = HandFactory()
        graph = GraphFactory(hand=hand)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            hand.date.min_weight = 990
            hand.date.save(update_fields=["min_weight"])

        assert ("graphs", [graph.pk]) in enqueued

    def test_renaming_a_scribe_syncs_graphs_through_its_hands(self, enqueued, django_capture_on_commit_callbacks):
        from apps.annotations.tests.factories import GraphFactory
        from apps.scribes.tests.factories import HandFactory, ScribeFactory

        scribe = ScribeFactory()
        graph = GraphFactory(hand=HandFactory(scribe=scribe))
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            scribe.name = "William of Kelso"
            scribe.save(update_fields=["name"])

        assert ("scribes", [scribe.pk]) in enqueued
        assert ("graphs", [graph.pk]) in enqueued

    def test_editing_a_manuscript_syncs_everything_under_it(self, enqueued, django_capture_on_commit_callbacks):
        from apps.annotations.tests.factories import GraphFactory
        from apps.manuscripts.tests.factories import ImageTextFactory, ItemImageFactory, ItemPartFactory
        from apps.scribes.tests.factories import HandFactory

        part = ItemPartFactory()
        image = ItemImageFactory(item_part=part)
        hand = HandFactory(item_part=part)
        graph = GraphFactory(item_image=image)
        text = ImageTextFactory(item_image=image)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            part.custom_label = "Part A"
            part.save(update_fields=["custom_label"])

        assert ("item-parts", [part.pk]) in enqueued
        assert ("item-images", [image.pk]) in enqueued
        assert ("hands", [hand.pk]) in enqueued
        assert ("graphs", [graph.pk]) in enqueued
        assert ("texts", [text.pk]) in enqueued

    def test_deleting_an_image_syncs_its_own_id_and_its_manuscript(self, enqueued, django_capture_on_commit_callbacks):
        """Django clears an instance's pk once a delete finishes, so the
        resolvers must capture it while the receiver runs."""
        from apps.manuscripts.tests.factories import ItemImageFactory

        image = ItemImageFactory()
        image_pk, part_pk = image.pk, image.item_part_id
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            image.delete()

        assert ("item-images", [image_pk]) in enqueued
        assert ("item-parts", [part_pk]) in enqueued


@pytest.mark.django_db
class TestPublicStatusTransitions:
    """A text moving in or out of the public statuses must move its documents
    with it. The registry keeps non-public rows out of the index, so before
    incremental sync this only took effect on the next full reindex.
    """

    def test_a_draft_text_is_removed_from_the_texts_index(self):
        from apps.manuscripts.models import ImageText
        from apps.manuscripts.tests.factories import ImageTextFactory

        text = ImageTextFactory(status=ImageText.Status.DRAFT)
        fake_writer = MagicMock()

        IndexingService(writer=fake_writer).update_documents_by_ids(IndexType.TEXTS, [text.pk])

        fake_writer.update_documents.assert_not_called()
        fake_writer.delete_documents.assert_called_once_with(IndexType.TEXTS, [text.pk])

    def test_a_draft_text_has_its_derived_documents_cleared_by_filter(self):
        from apps.manuscripts.models import ImageText
        from apps.manuscripts.tests.factories import ImageTextFactory

        text = ImageTextFactory(status=ImageText.Status.DRAFT)
        fake_writer = MagicMock()

        IndexingService(writer=fake_writer).update_documents_by_ids(IndexType.CLAUSES, [text.pk])

        fake_writer.delete_documents_by_filter.assert_called_once_with(IndexType.CLAUSES, f"image_text IN [{text.pk}]")
        fake_writer.update_documents.assert_not_called()

    def test_a_published_text_is_indexed(self):
        from apps.manuscripts.models import ImageText
        from apps.manuscripts.tests.factories import ImageTextFactory

        text = ImageTextFactory(status=ImageText.Status.LIVE, content="<p>Willelmus rex</p>")
        fake_writer = MagicMock()

        IndexingService(writer=fake_writer).update_documents_by_ids(IndexType.TEXTS, [text.pk])

        fake_writer.delete_documents.assert_not_called()
        (index_type, docs), _ = fake_writer.update_documents.call_args
        assert index_type == IndexType.TEXTS
        assert docs[0]["id"] == text.pk


@pytest.mark.django_db
class TestSentinelRows:
    """The DigiPal import left an ItemPart at pk=-1, which the registration
    filters out of the index. Syncing it must be a no-op, not an error."""

    def test_syncing_the_sentinel_item_part_removes_it_rather_than_failing(self):
        fake_writer = MagicMock()

        IndexingService(writer=fake_writer).update_documents_by_ids(IndexType.ITEM_PARTS, [-1])

        fake_writer.update_documents.assert_not_called()
        fake_writer.delete_documents.assert_called_once_with(IndexType.ITEM_PARTS, [-1])

    def test_syncing_the_placeholder_scribe_removes_it(self):
        from apps.scribes.tests.factories import ScribeFactory

        ScribeFactory(pk=-1, name="[name] update records relations later")
        fake_writer = MagicMock()

        IndexingService(writer=fake_writer).update_documents_by_ids(IndexType.SCRIBES, [-1])

        fake_writer.update_documents.assert_not_called()
        fake_writer.delete_documents.assert_called_once_with(IndexType.SCRIBES, [-1])


@pytest.mark.django_db
class TestManuscriptSpineSync:
    """The models a manuscript's identity hangs off — its description, the item
    holding it, that item's repository, its date. Each is edited on its own
    backoffice page and each is copied into documents across several indexes.
    """

    @pytest.fixture(autouse=True)
    def _auto_sync(self, settings):
        settings.SEARCH_AUTO_SYNC = True

    @pytest.fixture
    def manuscript(self):
        """One manuscript with an image, a hand, an annotation and a text."""
        from apps.annotations.tests.factories import GraphFactory
        from apps.manuscripts.tests.factories import (
            CurrentItemFactory,
            HistoricalItemFactory,
            ImageTextFactory,
            ItemImageFactory,
            ItemPartFactory,
        )
        from apps.scribes.tests.factories import HandFactory

        current_item = CurrentItemFactory()
        historical_item = HistoricalItemFactory()
        part = ItemPartFactory(current_item=current_item, historical_item=historical_item)
        image = ItemImageFactory(item_part=part)
        return SimpleNamespace(
            current_item=current_item,
            repository=current_item.repository,
            historical_item=historical_item,
            date=historical_item.date,
            part=part,
            image=image,
            hand=HandFactory(item_part=part),
            graph=GraphFactory(item_image=image),
            text=ImageTextFactory(item_image=image),
        )

    def _assert_reaches_manuscript_documents(self, enqueued, ms):
        assert ("item-parts", [ms.part.pk]) in enqueued
        assert ("item-images", [ms.image.pk]) in enqueued
        assert ("graphs", [ms.graph.pk]) in enqueued
        assert ("texts", [ms.text.pk]) in enqueued

    def _assert_reaches_everything(self, enqueued, ms):
        self._assert_reaches_manuscript_documents(enqueued, ms)
        assert ("hands", [ms.hand.pk]) in enqueued

    def test_changing_the_manuscript_type_reaches_every_index(
        self, manuscript, enqueued, django_capture_on_commit_callbacks
    ):
        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            manuscript.historical_item.type = "letter"
            manuscript.historical_item.save(update_fields=["type"])

        self._assert_reaches_everything(enqueued, manuscript)

    def test_changing_a_shelfmark_reaches_every_index(self, manuscript, enqueued, django_capture_on_commit_callbacks):
        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            manuscript.current_item.shelfmark = "Add. Ch. 9999"
            manuscript.current_item.save(update_fields=["shelfmark"])

        self._assert_reaches_everything(enqueued, manuscript)

    def test_renaming_a_repository_reaches_every_index(self, manuscript, enqueued, django_capture_on_commit_callbacks):
        """`repository_name` and `repository_city` are facets on eight of the
        nine tabs, so a rename that only reached the Manuscripts tab would leave
        seven filter sidebars offering a name that no longer exists."""
        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            manuscript.repository.name = "British Library (renamed)"
            manuscript.repository.save(update_fields=["name"])

        self._assert_reaches_everything(enqueued, manuscript)

    def test_renaming_a_repositorys_place_reaches_every_index(
        self, manuscript, enqueued, django_capture_on_commit_callbacks
    ):
        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            manuscript.repository.place.name = "Londinium"
            manuscript.repository.place.save(update_fields=["name"])

        self._assert_reaches_everything(enqueued, manuscript)

    def test_an_origin_and_a_rename_of_its_place_rebuild_the_parts(
        self, manuscript, enqueued, django_capture_on_commit_callbacks
    ):
        from apps.manuscripts.tests.factories import HistoricalItemOriginFactory

        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            origin = HistoricalItemOriginFactory(historical_item=manuscript.historical_item)
        assert ("item-parts", [manuscript.part.pk]) in enqueued

        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            origin.place.name = "Christ Church, Canterbury"
            origin.place.save(update_fields=["name"])
        assert ("item-parts", [manuscript.part.pk]) in enqueued

        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            origin.delete()
        assert ("item-parts", [manuscript.part.pk]) in enqueued

    def test_correcting_a_date_reaches_every_index(self, manuscript, enqueued, django_capture_on_commit_callbacks):
        """Documents copy the date string *and* its numeric weights, which drive
        the date-range facet — so a stale weight returns wrong results rather
        than merely showing stale text."""
        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            manuscript.date.date = "1235 X 1242"
            manuscript.date.min_weight = 1235
            manuscript.date.save(update_fields=["date", "min_weight"])

        self._assert_reaches_everything(enqueued, manuscript)

    def test_a_hand_is_synced_through_its_own_date_not_its_manuscripts(
        self, manuscript, enqueued, django_capture_on_commit_callbacks
    ):
        from apps.common.tests.factories import DateFactory

        own_date = DateFactory(date="1300")
        manuscript.hand.date = own_date
        manuscript.hand.save(update_fields=["date"])
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            own_date.date = "1301"
            own_date.save(update_fields=["date"])

        assert ("hands", [manuscript.hand.pk]) in enqueued

    def test_deleting_a_date_still_syncs_the_manuscripts_that_referenced_it(
        self, manuscript, enqueued, django_capture_on_commit_callbacks
    ):
        """`HistoricalItem.date` is SET_NULL, and Django runs that update between
        the two delete signals, so resolving later than `pre_delete` finds nothing.
        """
        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            manuscript.date.delete()

        self._assert_reaches_manuscript_documents(enqueued, manuscript)


@pytest.mark.django_db(transaction=True)
class TestTagWriteOrdering:
    """DRF writes `tags` after `save()` and `on_commit` fires immediately, so a
    sync can be queued before the tag rows land.

    `transaction=True` is required: under the usual test transaction `on_commit`
    never runs, which would hide it.
    """

    @pytest.fixture(autouse=True)
    def _auto_sync(self, settings):
        settings.SEARCH_AUTO_SYNC = True

    def test_tags_are_visible_when_the_sync_is_queued(self, management_client, monkeypatch):
        from apps.manuscripts.models import ItemImage
        from apps.manuscripts.tests.factories import ItemImageFactory

        image = ItemImageFactory()
        seen: list[tuple[str, list[str]]] = []

        def record(segment, pks):
            tags = sorted(tag.name for tag in ItemImage.objects.get(pk=image.pk).tags.all())
            seen.append((segment, tags))

        monkeypatch.setattr("apps.search.signals.sync_search_documents.delay", record)

        response = management_client.patch(
            f"/api/v1/manuscripts/management/item-images/{image.pk}/",
            {"tags": ["damaged"]},
            format="json",
        )
        assert response.status_code == 200

        queued = [tags for segment, tags in seen if segment == "item-images"]
        assert queued, "no item-images sync was queued for the tag write"
        assert any("damaged" in tags for tags in queued), f"every queued sync ran before the tag rows landed: {queued}"


@pytest.mark.django_db
class TestTaxonomySync:
    """The palaeographic and bibliographic vocabularies. Their names are facets
    on the Graphs, Images and Manuscripts tabs, so a rename that did not reach
    the index leaves a filter offering a value that no longer exists.
    """

    @pytest.fixture(autouse=True)
    def _auto_sync(self, settings):
        settings.SEARCH_AUTO_SYNC = True

    @pytest.fixture
    def annotated(self):
        from apps.annotations.tests.factories import GraphComponentFactory, GraphFactory
        from apps.manuscripts.tests.factories import ItemImageFactory
        from apps.symbols_structure.tests.factories import (
            AllographFactory,
            ComponentFactory,
            FeatureFactory,
            PositionFactory,
        )

        image = ItemImageFactory()
        allograph = AllographFactory()
        graph = GraphFactory(item_image=image, allograph=allograph)
        component = ComponentFactory()
        feature = FeatureFactory()
        graph_component = GraphComponentFactory(graph=graph, component=component)
        graph_component.features.add(feature)
        position = PositionFactory()
        graph.positions.add(position)
        return SimpleNamespace(
            image=image,
            graph=graph,
            allograph=allograph,
            character=allograph.character,
            component=component,
            feature=feature,
            position=position,
        )

    def _assert_reaches_annotations(self, enqueued, a):
        assert ("graphs", [a.graph.pk]) in enqueued
        assert ("item-images", [a.image.pk]) in enqueued

    @pytest.mark.parametrize("target", ["allograph", "character", "component", "feature", "position"])
    def test_renaming_a_symbol_reaches_its_annotations(
        self, annotated, enqueued, django_capture_on_commit_callbacks, target
    ):
        row = getattr(annotated, target)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            row.name = f"{target}-renamed"
            row.save(update_fields=["name"])

        self._assert_reaches_annotations(enqueued, annotated)

    def test_editing_a_catalogue_number_reaches_the_documents_that_print_it(
        self, enqueued, django_capture_on_commit_callbacks
    ):
        from apps.manuscripts.tests.factories import (
            CatalogueNumberFactory,
            HistoricalItemFactory,
            ImageTextFactory,
            ItemImageFactory,
            ItemPartFactory,
        )
        from apps.scribes.tests.factories import HandFactory

        historical_item = HistoricalItemFactory()
        catalogue_number = CatalogueNumberFactory(historical_item=historical_item)
        part = ItemPartFactory(historical_item=historical_item)
        hand = HandFactory(item_part=part)
        text = ImageTextFactory(item_image=ItemImageFactory(item_part=part))
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            catalogue_number.number = "Ker 236"
            catalogue_number.save(update_fields=["number"])

        assert ("item-parts", [part.pk]) in enqueued
        assert ("hands", [hand.pk]) in enqueued
        assert ("texts", [text.pk]) in enqueued

    def test_renaming_a_bibliographic_source_reaches_the_same_documents(
        self, enqueued, django_capture_on_commit_callbacks
    ):
        """`str(CatalogueNumber)` is `"{catalogue.label} {number}"`, so the
        source's label is printed in every document showing a catalogue number.
        """
        from apps.manuscripts.tests.factories import CatalogueNumberFactory, HistoricalItemFactory, ItemPartFactory

        historical_item = HistoricalItemFactory()
        catalogue_number = CatalogueNumberFactory(historical_item=historical_item)
        part = ItemPartFactory(historical_item=historical_item)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            catalogue_number.catalogue.label = "Ker"
            catalogue_number.catalogue.save(update_fields=["label"])

        assert ("item-parts", [part.pk]) in enqueued

    def test_renaming_a_description_source_reaches_the_manuscripts_it_describes(
        self, enqueued, django_capture_on_commit_callbacks
    ):
        from apps.manuscripts.tests.factories import HistoricalItemDescriptionFactory, ItemPartFactory

        part = ItemPartFactory()
        description = HistoricalItemDescriptionFactory(historical_item=part.historical_item)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            description.source.label = "G."
            description.source.save(update_fields=["label"])

        assert ("item-parts", [part.pk]) in enqueued

    def test_renaming_a_format_reaches_the_manuscripts_using_it(self, enqueued, django_capture_on_commit_callbacks):
        from apps.manuscripts.tests.factories import HistoricalItemFactory, ItemPartFactory

        historical_item = HistoricalItemFactory()
        part = ItemPartFactory(historical_item=historical_item)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            historical_item.format.name = "codex"
            historical_item.format.save(update_fields=["name"])

        assert ("item-parts", [part.pk]) in enqueued


@pytest.mark.django_db
class TestFurtherDenormalizations:
    """Values documents copy from places the model graph does not make obvious."""

    @pytest.fixture(autouse=True)
    def _auto_sync(self, settings):
        settings.SEARCH_AUTO_SYNC = True

    def test_a_scribe_is_synced_through_its_period(self, enqueued, django_capture_on_commit_callbacks):
        """`Scribe.period` is a Date as well, and the scribe document prints it."""
        from apps.scribes.tests.factories import ScribeFactory

        scribe = ScribeFactory()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            scribe.period.date = "1200 X 1250"
            scribe.period.save(update_fields=["date"])

        assert ("scribes", [scribe.pk]) in enqueued

    def test_a_hand_is_synced_through_its_scribe(self, enqueued, django_capture_on_commit_callbacks):
        hand = HandFactory()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            hand.scribe.name = "Eadwig Basan"
            hand.scribe.save(update_fields=["name"])

        assert ("hands", [hand.pk]) in enqueued

    def test_a_hand_is_synced_through_its_descriptions(self, enqueued, django_capture_on_commit_callbacks):
        from apps.scribes.tests.factories import HandDescriptionFactory, HandFactory

        hand = HandFactory()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            description = HandDescriptionFactory(hand=hand)
        assert ("hands", [hand.pk]) in enqueued

        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            description.delete()
        assert ("hands", [hand.pk]) in enqueued

    def test_a_manuscript_is_synced_through_its_descriptions(self, enqueued, django_capture_on_commit_callbacks):
        from apps.manuscripts.tests.factories import (
            BibliographicSourceFactory,
            HistoricalItemDescriptionFactory,
            ItemPartFactory,
        )

        part = ItemPartFactory()
        source = BibliographicSourceFactory()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            description = HistoricalItemDescriptionFactory(historical_item=part.historical_item, source=source)
        assert ("item-parts", [part.pk]) in enqueued

        enqueued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            description.delete()
        assert ("item-parts", [part.pk]) in enqueued

    def test_renaming_a_place_rebuilds_its_hands_and_their_graphs(self, enqueued, django_capture_on_commit_callbacks):
        """Hand and graph documents both print the hand's Place name."""
        from apps.annotations.tests.factories import GraphFactory
        from apps.scribes.tests.factories import HandFactory

        hand = HandFactory()
        graph = GraphFactory(hand=hand)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            hand.place.name = "Dunfermline"
            hand.place.save(update_fields=["name"])

        assert ("hands", [hand.pk]) in enqueued
        assert ("graphs", [graph.pk]) in enqueued

    def test_renaming_a_scriptorium_rebuilds_its_scribes(self, enqueued, django_capture_on_commit_callbacks):
        from apps.scribes.tests.factories import ScribeFactory

        scribe = ScribeFactory()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            scribe.scriptorium.name = "Christ Church, Canterbury"
            scribe.scriptorium.save(update_fields=["name"])

        assert ("scribes", [scribe.pk]) in enqueued

    def test_redrawing_a_text_region_rebuilds_the_text_documents(self, enqueued, django_capture_on_commit_callbacks):
        """Text-derived documents bake a TEXT graph's polygon in as
        `annotation_coordinates`, which is what crops a clause card's thumbnail.
        """
        from apps.annotations.tests.factories import GraphFactory
        from apps.manuscripts.tests.factories import ImageTextFactory, ItemImageFactory

        image = ItemImageFactory()
        text = ImageTextFactory(item_image=image)
        graph = GraphFactory(item_image=image, annotation_type=Graph.AnnotationType.TEXT)
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            graph.annotation = {"type": "Polygon", "coordinates": [[[1, 2], [3, 4]]]}
            graph.save(update_fields=["annotation"])

        assert ("texts", [text.pk]) in enqueued
        assert ("clauses", [text.pk]) in enqueued

    def test_a_fixture_load_does_not_queue_a_sync(self, enqueued, django_capture_on_commit_callbacks):
        """`loaddata` sends post_save with `raw=True` while related rows may not
        exist yet, and a restore is followed by a reindex anyway.
        """
        from django.db.models.signals import post_save

        from apps.manuscripts.models import ItemImage
        from apps.manuscripts.tests.factories import ItemImageFactory

        image = ItemImageFactory()
        enqueued.clear()

        with django_capture_on_commit_callbacks(execute=True):
            post_save.send(sender=ItemImage, instance=image, created=False, raw=True)
        assert enqueued == []

        with django_capture_on_commit_callbacks(execute=True):
            post_save.send(sender=ItemImage, instance=image, created=False, raw=False)
        assert enqueued, "a non-raw save should still queue a sync"


@pytest.mark.django_db
def test_a_broker_outage_does_not_fail_the_write(monkeypatch, settings, django_capture_on_commit_callbacks):
    """A search outage must never turn a committed write into a 500; the runbook recovers with a reindex."""
    from apps.manuscripts.models import ItemImage
    from apps.manuscripts.tests.factories import ItemImageFactory

    settings.SEARCH_AUTO_SYNC = True

    def broker_down(*args, **kwargs):
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr("apps.search.signals.sync_search_documents.delay", broker_down)
    log = MagicMock()
    monkeypatch.setattr("apps.search.signals.logger", log)

    with django_capture_on_commit_callbacks(execute=True):
        image = ItemImageFactory()

    assert ItemImage.objects.filter(pk=image.pk).exists()
    assert log.exception.called
    assert "Could not queue" in log.exception.call_args.args[0]


class TestIncrementalWritesWaitForMeilisearch:
    """Meilisearch fails tasks asynchronously; an incremental write that does not wait looks like a success."""

    def _writer(self, status: str) -> MeilisearchIndexWriter:
        writer = MeilisearchIndexWriter()
        writer._client = MagicMock()
        writer._client.wait_for_task.return_value = SimpleNamespace(status=status, error={"code": "invalid_document"})
        return writer

    def test_a_rejected_document_raises(self):
        with pytest.raises(MeilisearchError, match="invalid_document"):
            self._writer("failed").update_documents(IndexType.GRAPHS, [{"id": "not-an-int"}])

    def test_a_rejected_delete_raises(self):
        with pytest.raises(MeilisearchError):
            self._writer("failed").delete_documents(IndexType.GRAPHS, [1])

    def test_a_succeeded_task_passes(self):
        writer = self._writer("succeeded")
        writer.update_documents(IndexType.GRAPHS, [{"id": 1}])
        writer.delete_documents(IndexType.GRAPHS, [1])
        assert writer._client.wait_for_task.call_count == 2


@pytest.mark.django_db
class TestIncrementalSyncAgainstMeilisearch:
    """A live Meilisearch (skipped without one): what the stored document looks like after a sync."""

    def test_a_field_cleared_on_the_row_is_gone_from_its_document(self):
        image = ItemImageFactory()
        region = text_region(image)
        region.hand = HandFactory(item_part=image.item_part, name="Main Hand")
        region.save()
        service = IndexingService()
        try:
            service.update_documents_by_ids(IndexType.GRAPHS, [region.pk])
        except MeilisearchCommunicationError:
            pytest.skip("Meilisearch is not available.")
        reader = MeilisearchIndexReader()
        try:
            assert reader.get_document_by_id(IndexType.GRAPHS, region.pk)["hand_name"] == "Main Hand"

            Graph.objects.filter(pk=region.pk).update(hand=None)
            service.update_documents_by_ids(IndexType.GRAPHS, [region.pk])

            stored = reader.get_document_by_id(IndexType.GRAPHS, region.pk)
            assert stored["id"] == region.pk
            assert "hand_name" not in stored
            assert "scribe" not in stored
        finally:
            service.delete_documents_by_ids(IndexType.GRAPHS, [region.pk])
