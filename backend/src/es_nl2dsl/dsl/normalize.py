"""Canonical form of an ES query so semantically equal queries compare equal."""

from __future__ import annotations

import json
import math
import re
from datetime import UTC, datetime
from typing import Any

_BOUNDS = ("gte", "gt", "lte", "lt")
_BARE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.]+(Z|[+-]\d{2}:?\d{2})?")


def _norm_bound(op: str, v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, int | float):
        return float(v)
    if isinstance(v, str):
        # ES rounds a bare date up to end of day for gt/lte, so it is not midnight there
        if _BARE_DATE.fullmatch(v):
            if op not in ("gte", "lt"):
                return v
        elif not _DATETIME.fullmatch(v):
            return v  # date math, numeric strings, anything else
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return v  # date math such as "now-7d", or a plain string
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        s = dt.astimezone(UTC).isoformat()
        return s.removesuffix("+00:00") + "Z"
    return v


def _key(c: dict[str, Any]) -> str:
    return json.dumps(c, sort_keys=True)


def _norm_value(v: Any) -> Any:
    """A numeric string becomes its number only if it round-trips exactly ("8080" -> 8080,
    "1.5" -> 1.5); "06", "+5" or "1e3" stay strings, since they may be keyword values."""
    if not isinstance(v, str):
        return v
    try:
        i = int(v)
    except ValueError:
        pass
    else:
        return i if str(i) == v else v
    try:
        f = float(v)
    except ValueError:
        return v
    return f if math.isfinite(f) and str(f) == v else v


def _norm_term(spec: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for field, val in spec.items():
        if isinstance(val, dict) and "value" in val:
            out[field] = {**val, "value": _norm_value(val["value"])}  # pyright: ignore[reportUnknownArgumentType]
        else:
            out[field] = _norm_value(val)
    return out


def _norm_bool(body: dict[str, Any]) -> dict[str, Any]:
    clauses: dict[str, list[dict[str, Any]]] = {}
    for key, val in body.items():
        if key in ("filter", "must", "should", "must_not"):
            items: list[dict[str, Any]] = val if isinstance(val, list) else [val]  # pyright: ignore[reportUnknownVariableType]
            clauses.setdefault("filter" if key == "must" else key, []).extend(
                _norm_clause(c) for c in items
            )
    rest = {k: v for k, v in body.items() if k not in ("filter", "must", "should", "must_not")}
    # a filter-only child bool is just more filters of its parent
    merged: list[dict[str, Any]] = []
    for c in clauses.get("filter", []):
        child = c.get("bool")
        if child is not None and set(child) == {"filter"}:
            merged.extend(child["filter"])
        else:
            merged.append(c)
    if merged:
        clauses["filter"] = merged
    out: dict[str, Any] = {k: sorted(v, key=_key) for k, v in clauses.items() if v}
    out.update(rest)
    return out


def _norm_clause(c: dict[str, Any]) -> dict[str, Any]:
    if "bool" in c and len(c) == 1:
        body = _norm_bool(c["bool"])
        if not body:
            return {"match_all": {}}
        if set(body) == {"filter"} and len(body["filter"]) == 1:
            return body["filter"][0]
        if set(body) == {"should"} and len(body["should"]) == 1:
            return body["should"][0]
        return {"bool": body}
    if "term" in c and len(c) == 1 and isinstance(c["term"], dict):
        return {"term": _norm_term(c["term"])}  # pyright: ignore[reportUnknownArgumentType]
    if "terms" in c and len(c) == 1:
        spec = c["terms"]
        if len(spec) == 1:
            ((field, values),) = spec.items()
            if isinstance(values, list):
                # a terms set: order and duplicates do not change the matches
                unique = {_key({"v": v}): v for v in map(_norm_value, values)}  # pyright: ignore[reportUnknownArgumentType]
                vals = [unique[k] for k in sorted(unique)]
                if len(vals) == 1:
                    return {"term": {field: vals[0]}}
                return {"terms": {field: vals}}
        return {"terms": spec}
    if "range" in c and len(c) == 1:
        return {
            "range": {
                field: spec
                if "time_zone" in spec or "format" in spec
                else {k: _norm_bound(k, v) if k in _BOUNDS else v for k, v in spec.items()}
                for field, spec in c["range"].items()
            }
        }
    return c


def normalize(es_query: dict[str, Any]) -> dict[str, Any]:
    """Normalize a query clause, or a whole search body (its ``query`` is normalized)."""
    if isinstance(es_query.get("query"), dict):
        return {**es_query, "query": _norm_clause(es_query["query"])}
    return _norm_clause(es_query)
