import rest_framework
from rest_framework.test import APITestCase

from apps.annotations.models import Graph, GraphComponent
from apps.annotations.tests.factories import GraphFactory
from apps.common.tests.query_counts import assert_query_count_constant
from apps.manuscripts.tests.factories import ItemImageFactory, ItemPartFactory, catalogued_item_part
from apps.scribes.tests.factories import HandFactory
from apps.symbols_structure.tests.factories import AllographFactory, ComponentFactory, FeatureFactory, PositionFactory
from apps.users.tests.factories import SuperuserFactory, UserFactory


class TestGraphViewSet(APITestCase):
    def setUp(self):
        superuser = SuperuserFactory()
        self.client.force_authenticate(user=superuser)
        self.item_image = ItemImageFactory()
        self.item_part = self.item_image.item_part
        self.allograph = AllographFactory()
        self.hand = HandFactory(item_part=self.item_part)

        self.graphs = GraphFactory.create_batch(3, item_image=self.item_image, allograph=self.allograph, hand=self.hand)

        # adds a structure of components and features
        self.features = FeatureFactory.create_batch(4)
        self.components = ComponentFactory.create_batch(3)
        for component in self.components[:2]:
            gc = GraphComponent.objects.create(graph=self.graphs[0], component=component)
            gc.features.set(self.features)

        self.positions = PositionFactory.create_batch(3)

    def test_list_graphs(self):
        response = self.client.get(f"/api/v1/manuscripts/graphs/?item_image={self.item_image.id}")
        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        assert len(response.data) == 3, response.data
        assert len(response.data[0]["graphcomponent_set"]) == 2, response.data
        assert len(response.data[0]["graphcomponent_set"][0]["features"]) == 4, response.data

        first_graph = next(item for item in response.data if item["id"] == self.graphs[0].id)
        second_graph = next(item for item in response.data if item["id"] == self.graphs[1].id)

        assert first_graph["num_features"] == 8, response.data
        assert first_graph["is_described"] is True, response.data
        assert second_graph["num_features"] == 0, response.data
        assert first_graph["item_part"] == self.item_part.id, response.data
        assert first_graph["allograph_name"] == self.allograph.name, response.data
        assert first_graph["image_iiif"], response.data
        assert second_graph["is_described"] is False, response.data

    def test_filter_graphs(self):
        other_item_image = ItemImageFactory()
        GraphFactory.create_batch(4, item_image=other_item_image, allograph=self.allograph)

        response = self.client.get("/api/v1/manuscripts/graphs/")
        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        assert response.data["count"] == 7, response.data

        response = self.client.get(f"/api/v1/manuscripts/graphs/?item_image={other_item_image.id}")
        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        assert len(response.data) == 4, response.data

    def test_filter_graphs_by_id_in(self):
        # Happy path: select specific IDs across the dataset
        target_ids = [self.graphs[0].id, self.graphs[2].id]
        response = self.client.get(f"/api/v1/manuscripts/graphs/?id__in={target_ids[0]},{target_ids[1]}")
        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        assert len(response.data) == 2, response.data
        returned_ids = {item["id"] for item in response.data}
        assert returned_ids == set(target_ids)

        # Unknown/nonexistent IDs are gracefully omitted (no error)
        response = self.client.get(f"/api/v1/manuscripts/graphs/?id__in={target_ids[0]},999999")
        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        assert len(response.data) == 1, response.data
        assert response.data[0]["id"] == target_ids[0]

    def test_filter_graphs_id_in_composes_with_other_filters(self):
        other_item_image = ItemImageFactory()
        other_graph = GraphFactory(item_image=other_item_image, allograph=self.allograph, hand=self.hand)

        # Query combines id__in and item_image filter
        id_list = f"{self.graphs[0].id},{other_graph.id}"
        response = self.client.get(f"/api/v1/manuscripts/graphs/?id__in={id_list}&item_image={self.item_image.id}")
        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        assert len(response.data) == 1, response.data
        assert response.data[0]["id"] == self.graphs[0].id

    def test_image_iiif_is_per_graph_not_shared(self):
        """A cross-manuscript selection must crop each graph from its own image;
        one shared image would preview the wrong folio for every other row."""
        other_image = ItemImageFactory()
        other_graph = GraphFactory(item_image=other_image, allograph=self.allograph, hand=self.hand)

        response = self.client.get(f"/api/v1/manuscripts/graphs/?id__in={self.graphs[0].id},{other_graph.id}")
        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data

        by_id = {item["id"]: item for item in response.data}
        assert by_id[self.graphs[0].id]["image_iiif"] == self.item_image.image.iiif.info
        assert by_id[other_graph.id]["image_iiif"] == other_image.image.iiif.info
        assert by_id[self.graphs[0].id]["item_part"] != by_id[other_graph.id]["item_part"]

    def test_hydration_does_not_cost_a_query_per_graph(self):
        """A narrowed list is unpaginated, so a per-row lookup for these fields
        would scale with the whole selection."""
        assert_query_count_constant(
            self.client,
            f"/api/v1/manuscripts/graphs/?hand={self.hand.id}",
            lambda n: GraphFactory.create_batch(
                n, item_image=ItemImageFactory(), allograph=self.allograph, hand=self.hand
            ),
        )

    def test_management_list_query_count_does_not_grow_with_rows(self):
        def add_graphs(n: int) -> None:
            for i in range(n):
                GraphFactory(item_image__item_part=ItemPartFactory() if i % 2 else catalogued_item_part())

        assert_query_count_constant(self.client, "/api/v1/management/annotations/graphs/", add_graphs)

    def test_id_in_rejects_non_numeric_input(self):
        """django-filter validates before the queryset runs; without that this
        is an unhandled ValueError, i.e. a 500."""
        response = self.client.get("/api/v1/manuscripts/graphs/?id__in=1,abc")
        assert response.status_code == rest_framework.status.HTTP_400_BAD_REQUEST, response.data
        assert "id__in" in response.data

    def test_narrowed_list_is_unpaginated(self):
        # A dense folio can carry far more graphs than the project-wide default
        # PAGE_SIZE (20). The gallery at /manuscripts/.../annotations consumes
        # this endpoint as a flat array, so pagination here would silently drop
        # graphs. Pin the unpaginated contract against a future DRF settings
        # change re-introducing a cap.
        dense_image = ItemImageFactory()
        GraphFactory.create_batch(25, item_image=dense_image, allograph=self.allograph, hand=self.hand)

        ids = ",".join(str(pk) for pk in dense_image.graphs.values_list("pk", flat=True))
        for query, expected in (
            (f"item_image={dense_image.id}", 25),
            (f"item_image={dense_image.id}&annotation_type=image", 25),
            (f"hand={self.hand.id}", 28),
            (f"id__in={ids}", 25),
        ):
            with self.subTest(query=query):
                response = self.client.get(f"/api/v1/manuscripts/graphs/?{query}")
                assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
                # A flat list (not a {count, results} envelope) of every match.
                assert isinstance(response.data, list), response.data
                assert len(response.data) == expected, response.data

    def test_wide_list_is_paged(self):
        """Without a filter that bounds it, the list would return the whole corpus."""
        GraphFactory.create_batch(22, item_image=self.item_image, allograph=self.allograph, hand=self.hand)

        for query, page_size in (
            ("", 20),
            ("limit=1", 1),
            (f"allograph={self.allograph.id}", 20),
            ("annotation_type=image", 20),
            # An empty value is not applied as a filter, so it must not lift the bound.
            ("item_image=&hand=&id__in=", 20),
        ):
            with self.subTest(query=query):
                response = self.client.get(f"/api/v1/manuscripts/graphs/?{query}")
                assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
                assert response.data["count"] == 25, response.data
                assert len(response.data["results"]) == page_size, response.data

    def test_public_create_graph_is_not_allowed(self):
        response = self.client.post(
            "/api/v1/manuscripts/graphs/",
            data={
                "item_image": self.item_image.id,
                "annotation": {"x": 0, "y": 0, "width": 100, "height": 100},
                "allograph": self.allograph.id,
                "hand": self.hand.id,
                "graphcomponent_set": [
                    {
                        "component": self.components[0].id,
                        "features": [self.features[0].id, self.features[1].id],
                    },
                    {
                        "component": self.components[1].id,
                        "features": [self.features[2].id, self.features[3].id],
                    },
                ],
                "positions": [self.positions[0].id, self.positions[1].id],
            },
            format="json",
        )
        assert response.status_code == rest_framework.status.HTTP_405_METHOD_NOT_ALLOWED, response.data

    def test_viewer_create_standard_graph_with_note(self):
        response = self.client.post(
            "/api/v1/annotations/graphs/",
            data={
                "item_image": self.item_image.id,
                "annotation": {"x": 0, "y": 0, "width": 100, "height": 100},
                "annotation_type": Graph.AnnotationType.IMAGE,
                "allograph": self.allograph.id,
                "hand": self.hand.id,
                "note": "Visible standard note",
                "internal_note": "should be discarded",
                "graphcomponent_set": [],
                "positions": [],
            },
            format="json",
        )

        assert response.status_code == rest_framework.status.HTTP_201_CREATED, response.data
        assert response.data["annotation_type"] == Graph.AnnotationType.IMAGE
        assert response.data["note"] == "Visible standard note"
        assert response.data["internal_note"] == ""
        assert response.data["item_part"] == self.item_part.id, response.data
        assert response.data["allograph_name"] == self.allograph.name, response.data

        created_graph = Graph.objects.get(id=response.data["id"])
        assert created_graph.note == "Visible standard note"
        assert created_graph.internal_note == ""

    def test_viewer_create_standard_graph_requires_allograph_and_hand(self):
        response = self.client.post(
            "/api/v1/annotations/graphs/",
            data={
                "item_image": self.item_image.id,
                "annotation": {"x": 0, "y": 0, "width": 100, "height": 100},
                "annotation_type": Graph.AnnotationType.IMAGE,
                "graphcomponent_set": [],
                "positions": [],
            },
            format="json",
        )

        assert response.status_code == rest_framework.status.HTTP_400_BAD_REQUEST, response.data
        assert "allograph" in response.data
        assert "hand" in response.data

    def test_viewer_create_editorial_graph_without_allograph_or_hand(self):
        response = self.client.post(
            "/api/v1/annotations/graphs/",
            data={
                "item_image": self.item_image.id,
                "annotation": {"x": 0, "y": 0, "width": 100, "height": 100},
                "annotation_type": Graph.AnnotationType.EDITORIAL,
                "note": "should be discarded",
                "internal_note": "Private editorial note",
                "graphcomponent_set": [],
                "positions": [],
            },
            format="json",
        )

        assert response.status_code == rest_framework.status.HTTP_201_CREATED, response.data
        assert response.data["annotation_type"] == Graph.AnnotationType.EDITORIAL
        assert response.data["allograph"] is None
        assert response.data["hand"] is None
        assert response.data["note"] == ""
        assert response.data["internal_note"] == "Private editorial note"

        created_graph = Graph.objects.get(id=response.data["id"])
        assert created_graph.allograph is None
        assert created_graph.hand is None
        assert created_graph.note == ""
        assert created_graph.internal_note == "Private editorial note"

    def test_viewer_patch_text_graph_geometry_without_allograph(self):
        # A TEXT region carries no allograph/hand; reshaping it (geometry-only
        # PATCH) must not trip the standard-annotation allograph/hand rule.
        region = GraphFactory(
            item_image=self.item_image,
            annotation_type=Graph.AnnotationType.TEXT,
            allograph=None,
            hand=None,
        )
        response = self.client.patch(
            f"/api/v1/annotations/graphs/{region.id}/",
            data={"annotation": {"x": 5, "y": 6, "width": 7, "height": 8}},
            format="json",
        )

        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        region.refresh_from_db()
        assert region.annotation == {"x": 5, "y": 6, "width": 7, "height": 8}
        assert region.annotation_type == Graph.AnnotationType.TEXT
        assert region.allograph is None

    def test_anonymous_graph_list_hides_editorial_graphs(self):
        editorial = GraphFactory(
            item_image=self.item_image,
            annotation_type=Graph.AnnotationType.EDITORIAL,
            allograph=None,
            hand=None,
        )

        self.client.force_authenticate(user=None)
        response = self.client.get(f"/api/v1/manuscripts/graphs/?item_image={self.item_image.id}")

        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        assert editorial.id not in {item["id"] for item in response.data}

    def test_signed_in_graph_list_includes_editorial_graphs(self):
        editorial = GraphFactory(
            item_image=self.item_image,
            annotation_type=Graph.AnnotationType.EDITORIAL,
            allograph=None,
            hand=None,
        )

        self.client.force_authenticate(user=UserFactory())
        response = self.client.get(f"/api/v1/manuscripts/graphs/?item_image={self.item_image.id}")

        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
        assert editorial.id in {item["id"] for item in response.data}

    def test_management_create_graph(self):
        response = self.client.post(
            "/api/v1/management/annotations/graphs/",
            data={
                "item_image": self.item_image.id,
                "annotation": {"x": 0, "y": 0, "width": 100, "height": 100},
                "allograph": self.allograph.id,
                "hand": self.hand.id,
                "graphcomponent_set": [
                    {
                        "component": self.components[0].id,
                        "features": [self.features[0].id, self.features[1].id],
                    },
                    {
                        "component": self.components[1].id,
                        "features": [self.features[2].id, self.features[3].id],
                    },
                ],
                "positions": [self.positions[0].id, self.positions[1].id],
            },
            format="json",
        )
        assert response.status_code == rest_framework.status.HTTP_201_CREATED, response.data
        assert len(response.data["graphcomponent_set"]) == 2, response.data
        assert len(response.data["graphcomponent_set"][0]["features"]) == 2, response.data

        created_graph = Graph.objects.get(id=response.data["id"])
        assert created_graph.item_image == self.item_image
        assert created_graph.annotation == {"x": 0, "y": 0, "width": 100, "height": 100}
        assert created_graph.allograph == self.allograph
        assert created_graph.hand == self.hand
        assert created_graph.graphcomponent_set.count() == 2
        assert created_graph.graphcomponent_set.first().features.count() == 2
        assert created_graph.graphcomponent_set.last().features.count() == 2
        assert created_graph.positions.count() == 2
        assert response.data["num_features"] == 4, response.data
        assert response.data["is_described"] is True, response.data

    def test_patch_returns_the_description_it_saved(self):
        bare = self.graphs[1]
        described = {"graphcomponent_set": [{"component": self.components[0].id, "features": [self.features[0].id]}]}
        for prefix in ("/api/v1/annotations/graphs", "/api/v1/management/annotations/graphs"):
            for data, count in ((described, 1), ({"note": "x"}, 1), ({"graphcomponent_set": []}, 0)):
                with self.subTest(prefix=prefix, data=data):
                    response = self.client.patch(f"{prefix}/{bare.id}/", data=data, format="json")
                    assert response.status_code == rest_framework.status.HTTP_200_OK, response.data
                    assert response.data["num_features"] == count, response.data
                    assert response.data["is_described"] is (count > 0), response.data

    def test_graph_with_components_but_no_features_is_undescribed(self):
        graph = GraphFactory(item_image=self.item_image, allograph=self.allograph, hand=self.hand)
        GraphComponent.objects.create(graph=graph, component=self.components[0])
        GraphComponent.objects.create(graph=graph, component=self.components[1])

        response = self.client.get(f"/api/v1/manuscripts/graphs/?item_image={self.item_image.id}")
        assert response.status_code == rest_framework.status.HTTP_200_OK, response.data

        created = next(item for item in response.data if item["id"] == graph.id)
        assert len(created["graphcomponent_set"]) == 2, response.data
        assert created["num_features"] == 0, response.data
        assert created["is_described"] is False, response.data
