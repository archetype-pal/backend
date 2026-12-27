"""Compile URL `qb` (base64url JSON) query-builder trees into a Meilisearch filter."""

from __future__ import annotations

import base64
from collections.abc import Callable
import json
from typing import Any

from apps.search.filter_contract import (
    allowed_filter_attributes,
    empty_filter,
    escape_filter_value,
    normalize_filter_attribute,
)
from apps.search.registry import get_registration
from apps.search.types import IndexType


def _b64url_decode(raw: str) -> bytes | None:
    s = raw.strip().replace("-", "+").replace("_", "/")
    pad = (-len(s)) % 4
    if pad:
        s += "=" * pad
    try:
        return base64.b64decode(s, validate=True)
    except (ValueError, TypeError):  # fmt: skip
        return None


# The record ids whose `field` holds `value`: a "contains" condition is a search, which a filter cannot express.
MatchingIds = Callable[[str, str], list]


def parse_qb_param(raw: str, index_type: IndexType, matching_ids: MatchingIds) -> str | None:
    if not raw or not raw.strip():
        return None
    blob = _b64url_decode(raw)
    if not blob:
        return None
    try:
        data = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError):  # fmt: skip
        return None
    return _eval_node(data, index_type, matching_ids) if isinstance(data, dict) else None


def _filterable(field: str, index_type: IndexType) -> str | None:
    normalized = normalize_filter_attribute(field, index_type)
    return normalized if normalized in allowed_filter_attributes(index_type) else None


def _parse_number(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def _eval_cond(node: dict[str, Any], index_type: IndexType, matching_ids: MatchingIds) -> str | None:
    field_raw = str(node.get("field") or "").strip()
    op = str(node.get("op") or "is").lower()
    value, value_to = ("" if node.get(k) is None else str(node[k]).strip() for k in ("value", "valueTo"))

    if op == "contains":
        searched = normalize_filter_attribute(field_raw, index_type)
        if not value or searched not in get_registration(index_type).searchable_attributes:
            return None
        return f"id IN {json.dumps(matching_ids(searched, value))}"

    field = _filterable(field_raw, index_type)
    if not field:
        return None
    if op == "starts_with":
        return f"{field} STARTS WITH {escape_filter_value(value)}" if value else None
    if op == "is_empty":
        return empty_filter(field)
    if op == "is_not_empty":
        return f"NOT {empty_filter(field)}"
    if op in ("is", "is_not"):
        return f"{field} {'=' if op == 'is' else '!='} {escape_filter_value(value)}"
    low, high = _parse_number(value), _parse_number(value_to)
    if op == "gte" and low is not None:
        return f"{field} >= {low}"
    if op == "lte" and low is not None:
        return f"{field} <= {low}"
    if op == "between" and low is not None and high is not None:
        return f"({field} >= {low} AND {field} <= {high})"
    return None


def _eval_node(node: dict[str, Any], index_type: IndexType, matching_ids: MatchingIds) -> str | None:
    if node.get("t") == "cond":
        return _eval_cond(node, index_type, matching_ids)
    items = node.get("items")
    if node.get("t") != "group" or not isinstance(items, list):
        return None
    parts = [p for item in items if isinstance(item, dict) and (p := _eval_node(item, index_type, matching_ids))]
    if not parts:
        return None
    if str(node.get("op") or "AND").upper() == "OR":
        return "(" + " OR ".join(parts) + ")"
    return " AND ".join(f"({p})" if " OR " in p else p for p in parts)
