from django.db.models import QuerySet

from apps.common.services.site_features import get_site_features
from apps.scribes.models import Scribe
from apps.symbols_structure.models import Allograph


def hand_scribe_dating_shown() -> bool:
    return get_site_features().get("features", {}).get("handScribeDating") is True


def optimize_scribe_public_queryset(queryset: QuerySet[Scribe]) -> QuerySet[Scribe]:
    """Prefetch graph/allograph data so idiograph extraction stays query-free."""
    return queryset.select_related("period", "scriptorium").prefetch_related(
        "hand_set__graph_set__allograph__character", "probable_dates"
    )


def get_scribe_idiographs(scribe: Scribe) -> list[Allograph]:
    """Return a scribe's distinct idiographs, read from its hands' graphs.

    The graph manager hides trashed graphs, so prefetched and unprefetched
    reads agree; with `optimize_scribe_public_queryset` this costs no query.
    """
    idiographs_by_id: dict[int, Allograph] = {}
    for hand in scribe.hand_set.all():
        for graph in hand.graph_set.all():
            idiographs_by_id[graph.allograph.id] = graph.allograph
    return sorted(idiographs_by_id.values(), key=lambda allograph: allograph.name.lower())
