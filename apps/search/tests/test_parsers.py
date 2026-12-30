import pytest

from apps.search import filter_contract
from apps.search.meilisearch.filters import build_meilisearch_filter
from apps.search.parsers import parse_facet_attributes, parse_search_query
from apps.search.types import IndexType


def test_parse_facet_attributes_enforces_allowlist():
    params = {"facets": "type,repository_name,not_allowed"}
    facets = parse_facet_attributes(params, IndexType.ITEM_PARTS)
    assert facets == ["type", "repository_name"]


@pytest.mark.parametrize("index_type", [IndexType.TEXTS, IndexType.CLAUSES, IndexType.PEOPLE, IndexType.PLACES])
def test_status_is_not_a_default_facet_but_can_still_be_asked_for(index_type):
    # The public text indexes only hold Live and Reviewed rows, so the facet never narrows anything.
    assert "status" not in parse_facet_attributes({}, index_type)
    assert parse_facet_attributes({"facets": "status"}, index_type) == ["status"]


def test_parse_selected_facets_ignores_unknown_attributes():
    params = {"selected_facets": ["type:charter", "unknown:value"]}
    query = parse_search_query(params, IndexType.ITEM_PARTS)
    assert query.filter_spec.facets == {"type": ["charter"]}


def test_every_selected_value_of_a_facet_must_match():
    params = {
        "selected_facets": [
            "component_features:bowl - closed",
            "component_features:stem - long",
            "component_features:bowl - closed",
        ],
        "component_features": "ascender - split",
    }
    query = parse_search_query(params, IndexType.GRAPHS)

    assert query.filter_spec.facets == {"component_features": ["bowl - closed", "stem - long"]}
    assert build_meilisearch_filter(query.filter_spec) == (
        'component_features = "ascender - split" AND '
        'component_features = "bowl - closed" AND component_features = "stem - long"'
    )


def test_meilisearch_filter_ignores_disallowed_fields():
    # Sanitisation happens once, in the parser; the compiled filter must only name filterable fields.
    query = parse_search_query({"type": "charter", "unknown": "x"}, IndexType.ITEM_PARTS)
    assert build_meilisearch_filter(query.filter_spec) == 'type = "charter"'


_DATE_WINDOW = {"min_date": "1100", "max_date": "1200", "at_most_or_least": "at most", "date_diff": "25"}


def test_meilisearch_filter_keeps_date_range_on_dated_indexes():
    query = parse_search_query(_DATE_WINDOW, IndexType.ITEM_PARTS)
    assert build_meilisearch_filter(query.filter_spec) == (
        "date_max >= 1100 AND date_min <= 1200 AND date_min >= 1100 AND date_max <= 1125"
    )


@pytest.mark.parametrize("index_type", [IndexType.HANDS, IndexType.ITEM_IMAGES, IndexType.SCRIBES])
def test_meilisearch_filter_keeps_date_range_on_images_hands_and_scribes(index_type):
    # Images, hands and scribes carry the numeric bounds too, so the date window reaches them.
    query = parse_search_query(_DATE_WINDOW, index_type)
    assert build_meilisearch_filter(query.filter_spec) == (
        "date_max >= 1100 AND date_min <= 1200 AND date_min >= 1100 AND date_max <= 1125"
    )


def test_meilisearch_filter_drops_date_range_on_an_index_without_date_bounds(monkeypatch):
    # Meilisearch rejects a clause on a field that isn't filterable, which surfaced as a 500.
    monkeypatch.setattr(filter_contract, "allowed_filter_attributes", lambda index_type: {"id", "name"})
    query = parse_search_query(_DATE_WINDOW, IndexType.SCRIBES)
    assert build_meilisearch_filter(query.filter_spec) is None


def test_scribes_facet_on_their_period_by_default():
    assert {"date_min", "date_max"} <= set(parse_facet_attributes({}, IndexType.SCRIBES))


@pytest.mark.parametrize(
    ("index_type", "field"), [(IndexType.GRAPHS, "hand_date"), (IndexType.HANDS, "manuscript_date")]
)
def test_a_prefixed_date_window_filters_on_that_date(index_type, field):
    params = {f"{field}__{name}": value for name, value in _DATE_WINDOW.items()}
    query = parse_search_query({**params, "min_date": "1000"}, index_type)
    assert build_meilisearch_filter(query.filter_spec) == (
        f"date_max >= 1000 AND {field}_max >= 1100 AND {field}_min <= 1200"
        f" AND {field}_min >= 1100 AND {field}_max <= 1125"
    )


def test_a_prefixed_date_window_is_dropped_where_the_index_lacks_that_date():
    params = {f"hand_date__{name}": value for name, value in _DATE_WINDOW.items()}
    assert parse_search_query(params, IndexType.GRAPHS).filter_spec.date_windows
    assert build_meilisearch_filter(parse_search_query(params, IndexType.HANDS).filter_spec) is None


@pytest.mark.parametrize(("prefix", "field"), [("", "date"), ("hand_date__", "hand_date")])
def test_an_at_least_window_keeps_dates_ending_at_least_that_late(prefix, field):
    params = {f"{prefix}min_date": "1100", f"{prefix}at_most_or_least": "at least", f"{prefix}date_diff": "25"}
    query = parse_search_query(params, IndexType.GRAPHS)
    assert f"{field}_max >= 1125" in (build_meilisearch_filter(query.filter_spec) or "").split(" AND ")


@pytest.mark.parametrize(
    ("raw", "offset"),
    [("40", 40), ("-5", 0), ("abc", 0), ("1000000", 1_000_000), (str(2**64), 1_000_000)],
)
def test_parse_search_query_keeps_the_offset_within_the_reachable_hits(raw, offset):
    # No hit lies past the indexes' maxTotalHits (1,000,000).
    assert parse_search_query({"offset": raw}, IndexType.SCRIBES).offset == offset


def test_a_manuscript_search_can_be_limited_to_its_descriptions():
    query = parse_search_query({"q": "psalter", "search_field": "description"}, IndexType.ITEM_PARTS)

    assert query.attributes_to_search_on == ["description"]


def _sort(params, index_type=IndexType.ITEM_PARTS):
    spec = parse_search_query(params, index_type).sort_spec
    return None if spec is None else (spec.attribute, spec.ascending)


@pytest.mark.parametrize(
    ("index_type", "cropped"),
    [(IndexType.TEXTS, ["content"]), (IndexType.CLAUSES, []), (IndexType.ITEM_PARTS, ["description"])],
)
def test_only_the_lists_showing_a_snippet_crop(index_type, cropped):
    # A clause card shows its whole content, so only the texts and manuscripts lists — which
    # show a snippet of the transcription or description — ask Meilisearch to crop.
    query = parse_search_query({}, index_type)
    assert query.attributes_to_crop == cropped
    assert (query.crop_length is not None) == bool(cropped)


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"sort": "shelfmark"}, ("shelfmark", True)),
        ({"sort": "-shelfmark"}, ("shelfmark", False)),
        ({"sort": "shelfmark:asc"}, ("shelfmark", True)),
        ({"sort": "shelfmark:desc"}, ("shelfmark", False)),
        ({"ordering": "-date_max"}, ("date_max", False)),  # both parameter names are honoured
        ({"sort": "-repository_name_exact"}, ("repository_name", False)),  # the frontend's filter suffix
        # Unknown attributes are silently dropped rather than 400-ing.
        ({"sort": ""}, None),
        ({"sort": "not_sortable"}, None),
        ({"sort": "-not_sortable"}, None),
        ({"sort": "content:desc"}, None),
    ],
)
def test_sort_parsing(params, expected):
    assert _sort(params) == expected


@pytest.mark.parametrize(
    ("index_type", "attribute"),
    [
        # Every column that renders a sort button in the frontend's results table (#67).
        *[(IndexType.GRAPHS, a) for a in ("character", "character_type", "hand_name", "scribe", "locus", "type")],
        (IndexType.ITEM_PARTS, "format"),
        (IndexType.TEXTS, "status"),
        (IndexType.TEXTS, "language"),
        (IndexType.CLAUSES, "status"),
        (IndexType.PEOPLE, "status"),
        (IndexType.PLACES, "status"),
        *[(index, "locus") for index in (IndexType.ITEM_IMAGES, IndexType.TEXTS, IndexType.CLAUSES)],
        *[(index, a) for index in (IndexType.PEOPLE, IndexType.PLACES) for a in ("name", "locus")],
    ],
)
def test_every_column_with_a_sort_button_is_sortable(index_type, attribute):
    assert _sort({"ordering": f"-{attribute}_exact"}, index_type) == (attribute, False)


@pytest.mark.parametrize("attribute", ["date_min", "date_max"])
def test_scribes_sort_by_their_period(attribute):
    assert _sort({"ordering": f"-{attribute}"}, IndexType.SCRIBES) == (attribute, False)
