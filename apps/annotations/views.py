from django.db.models import Count, F
from django_filters import rest_framework as filters
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.annotations.models import Graph, GraphProposal
from apps.common.audit import audit_actor
from apps.common.permissions import CanAnnotate, IsSuperuser, can_annotate_editorially
from apps.common.viewsets import (
    ActionSerializerMixin,
    ManagementViewSet,
    TrashableViewSetMixin,
)

from .filters import GraphFilterSet
from .serializers import (
    GraphManagementSerializer,
    GraphProposalCorrectionSerializer,
    GraphProposalSerializer,
    GraphSerializer,
    GraphViewerWriteSerializer,
    GraphWriteManagementSerializer,
    ProposalThroughputQuerySerializer,
)
from .services import proposals, throughput


def _with_description(queryset):
    """The prefetches and the `num_features` annotation every graph serializer reads."""
    return queryset.prefetch_related(
        "positions", "graphcomponent_set__component", "graphcomponent_set__features"
    ).annotate(num_features=Count("graphcomponent__features"))


def _management_optimized(queryset):
    """Joins and annotation that `GraphManagementSerializer` needs, on any manager.

    Shared so the live list and the trash branches cannot drift apart:
    item_image__item_part because the serializer reads
    item_image.item_part.historical_item_id per row, the rest of the part's
    label path because `image_display` is `str(ItemImage)` (CurrentItem →
    Repository, or the catalogue numbers for a part with no current item),
    deleted_by because the trash list shows who trashed each row.
    """
    return _with_description(
        queryset.select_related(
            "allograph",
            "hand",
            "item_image__item_part__current_item__repository",
            "item_image__item_part__historical_item",
            "deleted_by",
        ).prefetch_related("item_image__item_part__historical_item__catalogue_numbers__catalogue")
    )


def _viewer_optimized(queryset):
    """Joins and annotation the viewer serializers (`GraphSerializer`, `GraphViewerWriteSerializer`) read."""
    return _with_description(queryset.select_related("allograph", "hand", "item_image"))


class GraphViewSet(viewsets.ReadOnlyModelViewSet):
    # Django drops Meta.ordering once a GROUP BY is present, so the annotate
    # silently leaves this public endpoint unordered. Order explicitly.
    queryset = _viewer_optimized(Graph.objects.all()).order_by("id")
    serializer_class = GraphSerializer
    filter_backends = [filters.DjangoFilterBackend]
    filterset_class = GraphFilterSet
    # Each narrows the list to one image, one hand or the ids asked for. The other
    # filters do not: most graphs share one annotation_type.
    unpaged_filters = ("item_image", "hand", "id__in")

    def get_queryset(self):
        return super().get_queryset().visible_to(getattr(self.request, "user", None))

    def paginate_queryset(self, queryset):
        # The viewers read a narrowed list whole, as a plain array. Anything wider is paged.
        # An empty value counts as absent, as it does for the filters.
        if any(self.request.query_params.get(name) for name in self.unpaged_filters):
            return None
        return super().paginate_queryset(queryset)


class GraphViewerWriteViewSet(
    TrashableViewSetMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Write-only endpoint for the image viewer; reads go through `GraphViewSet`.

    Partial updates only: the viewer always PATCHes, and a full PUT replace is
    not part of the documented contract (`schema.yaml`).
    """

    permission_classes = [CanAnnotate]
    http_method_names = ["post", "patch", "delete", "head", "options"]
    queryset = _viewer_optimized(Graph.objects.all())
    serializer_class = GraphViewerWriteSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if can_annotate_editorially(getattr(self.request, "user", None)):
            return queryset
        # Editorial annotations are managed only through the privileged
        # management API. Excluding them here means a non-superuser cannot
        # update or delete an editorial Graph by guessing its id.
        return queryset.exclude(annotation_type=Graph.AnnotationType.EDITORIAL)

    def perform_create(self, serializer):
        # Editorial rows 404 for non-superusers above, so they may not create one.
        # An update cannot make a row editorial: a graph's kind is fixed at creation.
        if (
            not can_annotate_editorially(getattr(self.request, "user", None))
            and serializer.validated_data.get("annotation_type") == Graph.AnnotationType.EDITORIAL
        ):
            raise PermissionDenied("Only superusers can make an annotation editorial.")
        super().perform_create(serializer)


class GraphManagementViewSet(TrashableViewSetMixin, ActionSerializerMixin, ManagementViewSet):
    # Graph.objects hides trashed rows, so every action here is safe by
    # default; only the trash branches below opt into all_objects.
    queryset = _management_optimized(Graph.objects.all())
    # Dict form so the trash can filter a `deleted_at` range. `exact` takes no
    # suffix, so the existing `?annotation_type=` / `?hand=` params are unchanged.
    filterset_fields = {
        "item_image": ["exact"],
        "annotation_type": ["exact"],
        "hand": ["exact"],
        "allograph": ["exact"],
        # Username, matching what the serializer exposes.
        "deleted_by__username": ["exact"],
        "deleted_at": ["gte", "lte"],
    }
    ordering_fields = [
        "id",
        "allograph__name",
        "hand__name",
        "item_image__item_part__current_item__repository__label",
        "item_image__item_part__current_item__shelfmark",
        "item_image__item_part__current_item_locus",
        "item_image__locus",
        "annotation_type",
        "created",
        "deleted_by__username",
        "deleted_at",
    ]

    serializer_class = GraphManagementSerializer
    action_serializer_classes = {
        "create": GraphWriteManagementSerializer,
        "update": GraphWriteManagementSerializer,
        "partial_update": GraphWriteManagementSerializer,
    }

    def get_queryset(self):
        if self.action in {"restore", "purge"}:
            # Both target the trash, so a live id 404s.
            return _management_optimized(Graph.all_objects.trashed())
        if self.action == "retrieve":
            # A row the trash list just handed out must be addressable by detail.
            return _management_optimized(Graph.all_objects.all())
        if self.action == "list":
            # BooleanField, not `in ("true", "1")`: `?deleted=True` — what requests
            # sends for a Python bool — must not silently return the live list.
            # allow_null so absent/blank/`null` mean "live", as clients emit them.
            field = serializers.BooleanField(allow_null=True)
            if field.to_internal_value(self.request.query_params.get("deleted")):
                return _management_optimized(Graph.all_objects.trashed()).order_by("-deleted_at")
        return super().get_queryset()

    @action(detail=False, methods=["get"], url_path="trash-actors")
    def trash_actors(self, request):
        """Usernames that currently have something in the trash.

        Backs the "deleted by" filter, so it never offers a value that returns
        no rows. Not `get_queryset()`: its `annotate()` GROUP BY would break the
        DISTINCT. The explicit `order_by` overrides `Meta.ordering`, which would
        otherwise add `id` to the SELECT and make rows distinct per row.
        """
        usernames = (
            Graph.all_objects.trashed()
            .exclude(deleted_by__isnull=True)
            .order_by("deleted_by__username")
            .values_list("deleted_by__username", flat=True)
            .distinct()
        )
        return Response(list(usernames))

    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        graph = self.get_object()
        graph.restore()
        return Response(self.get_serializer(graph).data)

    @action(detail=True, methods=["delete"])
    def purge(self, request, pk=None):
        """Hard-delete a trashed row. Unlike trash, this is a real delete: the
        pre_delete corresp-strip and the EditEvent `deleted` signal both fire."""
        graph = self.get_object()
        graph.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class GraphProposalManagementViewSet(viewsets.ReadOnlyModelViewSet):
    """The annotation review queue (AI programme W0.5).

    Read-only apart from the decisions and corrections: a proposal is accepted
    or rejected by a named human, who may first correct its letter, hand or box.
    Accepting is the only path by which machine output becomes an annotation.
    """

    permission_classes = [IsSuperuser]
    filter_backends = [filters.DjangoFilterBackend]
    filterset_fields = ["status", "item_image", "annotation_type", "ml_job"]
    # The image's label path is `ItemPart.display_label`'s: the current item's
    # repository, or the catalogue numbers for a part with no current item.
    # The newest request first, and within it the likeliest proposal: a model
    # files its proposals best first, so by creation alone the weakest of a
    # request would come first. Equally likely, the later filed comes first.
    queryset = (
        GraphProposal.objects.filter(requested_by__isnull=True)
        .select_related(
            "reviewer",
            "corrected_by",
            "allograph",
            "hand",
            "ml_job",
            "item_image__item_part__current_item__repository",
            "item_image__item_part__historical_item",
        )
        .prefetch_related("item_image__item_part__historical_item__catalogue_numbers__catalogue")
        .order_by(F("ml_job_id").desc(nulls_last=True), F("confidence").desc(nulls_last=True), "-pk")
    )
    serializer_class = GraphProposalSerializer

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        """Promote the proposal to a real annotation, recording the reviewer."""
        proposal = self.get_object()
        try:
            with audit_actor(request.user):
                graph = proposals.accept(proposal, reviewer=request.user)
        except proposals.ProposalError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response({"status": proposal.status, "graph_id": graph.pk}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], serializer_class=GraphProposalCorrectionSerializer)
    def correct(self, request, pk=None):
        """Change a pending proposal's letter, hand or box; it stays in the queue to be decided."""
        proposal = self.get_object()
        serializer = GraphProposalCorrectionSerializer(proposal, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data
        try:
            proposals.correct(
                proposal,
                reviewer=request.user,
                allograph_id=changes["allograph"].pk if "allograph" in changes else None,
                hand_id=changes["hand"].pk if "hand" in changes else None,
                annotation=changes.get("annotation"),
            )
        except proposals.ProposalError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(GraphProposalSerializer(self.get_object()).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        proposal = self.get_object()
        try:
            proposals.reject(proposal, reviewer=request.user, reason=request.data.get("reason", ""))
        except proposals.ProposalError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response({"status": proposal.status})

    @action(detail=False, methods=["get"])
    def depth(self, request):
        """Pending count — what the reviewer-capacity stop rule reads."""
        return Response({"pending": proposals.queue_depth()})

    @action(detail=False, methods=["get"], serializer_class=ProposalThroughputQuerySerializer)
    def throughput(self, request):
        """Each model's acceptance and the reviewers' time per decision, against annotating by hand."""
        window = ProposalThroughputQuerySerializer(data=request.query_params)
        window.is_valid(raise_exception=True)
        return Response(throughput.report(**window.validated_data))
