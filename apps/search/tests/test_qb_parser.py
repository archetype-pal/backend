"""Unit tests for the query-builder (`qb`) parser.

`parse_qb_param` compiles user-supplied base64url JSON into an expression that is
interpolated *raw* into the Meilisearch filter string, so these pin the two guards
on that path (the field allowlist and the value escaping), plus group precedence
and malformed input.
"""

import base64
import json

import pytest

from apps.search.qb_parser import parse_qb_param
from apps.search.types import IndexType

# SCRIBES filterable_attributes = ["id", "name", "period", "scriptorium", "date_min", "date_max"].
INDEX = IndexType.SCRIBES


def _qb(node: object) -> str:
    """Encode a query-builder tree the way the frontend does (base64url, unpadded)."""
    raw = json.dumps(node).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _no_search(field, value):
    raise AssertionError("not a search")


def _parse(tree, index=INDEX, matching_ids=_no_search):
    return parse_qb_param(_qb(tree), index, matching_ids)


def _cond(field, op, value=None, value_to=None) -> dict:
    node = {"t": "cond", "field": field, "op": op}
    if value is not None:
        node["value"] = value
    if value_to is not None:
        node["valueTo"] = value_to
    return node


def _group(op, *items) -> dict:
    return {"t": "group", "op": op, "items": list(items)}


@pytest.mark.parametrize(
    ("tree", "expr"),
    [
        # Only allow-listed fields survive; the frontend's `_exact` suffix is normalised.
        (_group("AND", _cond("evil", "is", "x"), _cond("scriptorium", "is", "Y")), 'scriptorium = "Y"'),
        (_cond("scriptorium_exact", "is", "Y"), 'scriptorium = "Y"'),
        # Values are escaped, never interpolated raw.
        (_cond("scriptorium", "is", 'va"lue'), 'scriptorium = "va\\"lue"'),
        (_cond("scriptorium", "is_not", "Y"), 'scriptorium != "Y"'),
        (
            _cond("scriptorium", "is_empty"),
            "(scriptorium NOT EXISTS OR scriptorium IS NULL OR scriptorium IS EMPTY)",
        ),
        (_cond("scriptorium", "starts_with", 'va"lue'), 'scriptorium STARTS WITH "va\\"lue"'),
        (_cond("id", "gte", "5"), "id >= 5.0"),
        (_cond("id", "lte", "9"), "id <= 9.0"),
        (_cond("id", "between", "1", "10"), "(id >= 1.0 AND id <= 10.0)"),
        (_cond("date_min", "gte", "1100"), "date_min >= 1100.0"),
        (_group("AND", _cond("scriptorium", "is", "A"), _cond("name", "is", "B")), 'scriptorium = "A" AND name = "B"'),
        (_group("OR", _cond("scriptorium", "is", "A"), _cond("name", "is", "B")), '(scriptorium = "A" OR name = "B")'),
        # An OR branch stays parenthesised inside an AND so precedence holds.
        (
            _group(
                "AND", _cond("scriptorium", "is", "A"), _group("OR", _cond("name", "is", "B"), _cond("name", "is", "C"))
            ),
            'scriptorium = "A" AND ((name = "B" OR name = "C"))',
        ),
    ],
)
def test_trees_compile_to_escaped_filter_expressions(tree, expr):
    assert _parse(tree) == expr


def test_contains_becomes_the_records_a_search_of_that_field_finds():
    searched = []

    def matching_ids(field, value):
        searched.append((field, value))
        return [3, "12_p0"]

    tree = _group("OR", _cond("name", "contains", "foo"), _cond("scriptorium", "is", "A"))

    assert _parse(tree, matching_ids=matching_ids) == '(id IN [3, "12_p0"] OR scriptorium = "A")'
    assert searched == [("name", "foo")]


@pytest.mark.parametrize("node", [_cond("name", "contains", " "), _cond("period", "contains", "x")])
def test_contains_needs_a_value_and_a_searchable_field(node):
    assert _parse(node) is None


@pytest.mark.parametrize(
    "encoded",
    [
        _qb(_cond("password", "is", "x")),  # unknown field
        _qb(_cond("id", "gte", "abc")),  # non-numeric value for a numeric operator
        _qb(_cond("id", "gt", "5")),  # the pre-#272 operator names are unknown now
        _qb(_cond("id", "between", "1")),  # missing bound
        _qb(_group("AND")),
        _qb([1, 2, 3]),  # not an object
        _qb({"t": "wat", "field": "scriptorium"}),  # unknown node type
        "",
        "   ",
        "!!!not base64!!!",
        base64.urlsafe_b64encode(b"not json").decode().rstrip("="),
    ],
)
def test_malformed_or_empty_input_yields_no_spec(encoded):
    assert parse_qb_param(encoded, INDEX, _no_search) is None
