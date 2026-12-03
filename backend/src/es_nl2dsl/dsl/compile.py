"""Compile the typed IR to an Elasticsearch search body."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from es_nl2dsl.dsl.ir import (
    BoolInner,
    BoolOuter,
    ExistsFilter,
    GeneratedQuery,
    RangeFilter,
    TermFilter,
    TermsFilter,
)
from es_nl2dsl.indices import IndexConfig

type Clause = TermFilter | TermsFilter | RangeFilter | ExistsFilter | BoolInner


def _iso(dt: datetime) -> str:
    s = dt.astimezone(UTC).isoformat()
    return s.removesuffix("+00:00") + "Z"


def _clause(c: Clause) -> dict[str, Any]:
    match c:
        case TermFilter():
            return {"term": {c.field: c.value}}
        case TermsFilter():
            return {"terms": {c.field: list(c.values)}}
        case RangeFilter():
            bounds: dict[str, Any] = {}
            for op in ("gte", "gt", "lte", "lt"):
                v = getattr(c, op)
                if v is not None:
                    bounds[op] = float(v) if isinstance(v, int) else v
            return {"range": {c.field: bounds}}
        case ExistsFilter():
            return {"exists": {"field": c.field}}
        case BoolInner():
            return {"bool": _bool_body(c)}


def _bool_body(b: BoolOuter | BoolInner, extra_filter: bool = False) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for key in ("filter", "should", "must_not"):
        clauses: list[Clause] = getattr(b, key)
        if clauses:
            body[key] = [_clause(c) for c in clauses]
    if b.minimum_should_match is not None:
        body["minimum_should_match"] = b.minimum_should_match
    elif "should" in body and (extra_filter or "filter" in body or "must_not" in body):
        # ES defaults minimum_should_match to 0 once a filter/must_not is present;
        # keep the should-only meaning (at least one) explicit.
        body["minimum_should_match"] = 1
    return body


def to_es(q: GeneratedQuery, cfg: IndexConfig, default_size: int = 20) -> dict[str, Any]:
    if q.abstain:
        raise ValueError("abstained queries are never compiled")
    has_time = q.time_range is not None and (
        q.time_range.gte is not None or q.time_range.lte is not None
    )
    body = _bool_body(q.where, extra_filter=has_time)
    if q.time_range is not None:
        bounds: dict[str, str] = {}
        if q.time_range.gte is not None:
            bounds["gte"] = _iso(q.time_range.gte)
        if q.time_range.lte is not None:
            bounds["lte"] = _iso(q.time_range.lte)
        if bounds:
            body["filter"] = [{"range": {cfg.time_field: bounds}}, *body.get("filter", [])]
    out: dict[str, Any] = {
        "query": {"bool": body} if body else {"match_all": {}},
        "size": q.size if q.size is not None else default_size,
    }
    if q.sort:
        out["sort"] = [{s.field: {"order": s.order}} for s in q.sort]
    if q.fields is not None:
        out["_source"] = {"includes": list(q.fields)}
    return out
