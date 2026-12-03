"""Deterministic policy validation applied after the model output has been parsed.

Each check is reported by name so the UI can show analysts exactly why a query was blocked.
"""

from __future__ import annotations

import difflib
import ipaddress
import math
import re
from datetime import UTC, datetime, timedelta
from typing import TypeGuard

from pydantic import BaseModel

from es_nl2dsl.dsl.ir import (
    BoolInner,
    ExistsFilter,
    GeneratedQuery,
    RangeFilter,
    TermFilter,
    TermsFilter,
    TimeRange,
)
from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.schema.profile import FieldInfo, IndexProfile

Leaf = TermFilter | TermsFilter | RangeFilter | ExistsFilter
Scalar = str | int | float | bool

_SORTABLE = {"numeric", "date", "keyword"}
_FALLBACK_VALUES = 5


class Check(BaseModel):
    name: str
    passed: bool
    detail: str


class PolicyReport(BaseModel):
    checks: list[Check]

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def apply_default_window(q: GeneratedQuery, cfg: IndexConfig) -> tuple[GeneratedQuery, bool]:
    """Fill a missing or half-open time range from ``cfg.data_span``.

    Deliberately the configured span, not the loaded one: the benchmark compiles gold and
    predicted queries with this same default, and a wider window does not change the hits.

    Returns the (possibly new) query and whether a default was applied.
    """
    start, end = _utc(cfg.data_span[0]), _utc(cfg.data_span[1])
    tr = q.time_range
    if tr is None:
        return q.model_copy(update={"time_range": TimeRange(gte=start, lte=end)}), True
    if tr.gte is not None and tr.lte is not None:
        return q, False
    new = TimeRange(gte=tr.gte if tr.gte is not None else start, lte=tr.lte or end)
    return q.model_copy(update={"time_range": new}), True


def _leaves(q: GeneratedQuery) -> list[Leaf]:
    out: list[Leaf] = []
    for clauses in (q.where.filter, q.where.should, q.where.must_not):
        for c in clauses:
            if isinstance(c, BoolInner):
                for inner in (c.filter, c.should, c.must_not):
                    out.extend(inner)
            else:
                out.append(c)
    return out


_DECIMAL = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")


def _is_number(v: object) -> TypeGuard[int | float]:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _as_float(v: object) -> float | None:
    """Finite number from an int/float or a plain decimal string; otherwise None."""
    if not (_is_number(v) or (isinstance(v, str) and _DECIMAL.fullmatch(v))):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _is_iso(v: object) -> bool:
    if not isinstance(v, str):
        return False
    try:
        datetime.fromisoformat(v)
    except ValueError:
        return False
    return True


def _is_ip_or_cidr(v: object) -> bool:
    if not isinstance(v, str):
        return False
    try:
        if "/" in v:
            ipaddress.ip_network(v, strict=False)
        else:
            ipaddress.ip_address(v)
    except ValueError:
        return False
    return True


def _term_value_ok(f: FieldInfo, v: Scalar) -> bool:
    if f.kind == "ip":
        return _is_ip_or_cidr(v)
    if f.kind == "numeric":
        return _as_float(v) is not None
    if f.kind == "boolean":
        return isinstance(v, bool)
    if f.kind == "keyword":
        return isinstance(v, str) or _is_number(v)
    return isinstance(v, str)  # text


def _fmt(v: object) -> str:
    return f'"{v}"' if isinstance(v, str) else str(v)


def _term_values(leaf: Leaf) -> list[Scalar]:
    if isinstance(leaf, TermFilter):
        return [leaf.value]
    if isinstance(leaf, TermsFilter):
        return list(leaf.values)
    return []


def _check_fields_known(q: GeneratedQuery, profile: IndexProfile) -> Check:
    names = [leaf.field for leaf in _leaves(q)]
    names += [s.field for s in q.sort]
    names += q.fields or []
    unknown = list(dict.fromkeys(n for n in names if profile.field(n) is None))
    if not unknown:
        return Check(name="fields_known", passed=True, detail="ok")
    known = [f.name for f in profile.fields]
    parts: list[str] = []
    for n in unknown:
        close = difflib.get_close_matches(n, known, n=3)
        parts.append(f"{n} (did you mean: {', '.join(close)}?)" if close else n)
    return Check(name="fields_known", passed=False, detail="Unknown field(s): " + "; ".join(parts))


def _check_field_types(q: GeneratedQuery, profile: IndexProfile) -> Check:
    problems: list[str] = []
    for leaf in _leaves(q):
        f = profile.field(leaf.field)
        if f is None or isinstance(leaf, ExistsFilter):
            continue
        if isinstance(leaf, RangeFilter):
            if f.kind not in ("numeric", "date"):
                problems.append(f"{f.name}: range is not allowed on a {f.kind} field")
                continue
            bounds = {"gte": leaf.gte, "gt": leaf.gt, "lte": leaf.lte, "lt": leaf.lt}
            for op, b in bounds.items():
                if b is None:
                    continue
                if f.kind == "numeric" and _as_float(b) is None:
                    problems.append(f"{f.name}: range {op} {_fmt(b)} is not a number")
                elif f.kind == "date" and not _is_iso(b):
                    problems.append(f"{f.name}: range {op} {_fmt(b)} is not an ISO date")
        else:
            for v in _term_values(leaf):
                if not _term_value_ok(f, v):
                    problems.append(f"{f.name}: value {_fmt(v)} does not fit a {f.kind} field")
    for s in q.sort:
        f = profile.field(s.field)
        if f is not None and f.kind not in _SORTABLE:
            problems.append(f"{f.name}: sort is not allowed on a {f.kind} field")
    if problems:
        return Check(name="field_types", passed=False, detail="; ".join(problems))
    return Check(name="field_types", passed=True, detail="ok")


def _value_key(f: FieldInfo, v: Scalar) -> str | float | None:
    if f.kind == "numeric":
        return _as_float(v)
    return str(v)


def _suggest(value: str, real: list[str]) -> list[str]:
    ci = [r for r in real if r.lower() == value.lower()]
    close = difflib.get_close_matches(value, real, n=3)
    lowered: dict[str, str] = {}
    for r in real:
        lowered.setdefault(r.lower(), r)
    close_ci = [lowered[m] for m in difflib.get_close_matches(value.lower(), list(lowered), n=3)]
    merged = list(dict.fromkeys(ci + close + close_ci))[:3]
    return merged or real[:_FALLBACK_VALUES]


def _check_known_values(q: GeneratedQuery, profile: IndexProfile) -> Check:
    problems: list[str] = []
    for leaf in _leaves(q):
        f = profile.field(leaf.field)
        if f is None or not f.enumerable or isinstance(leaf, (RangeFilter, ExistsFilter)):
            continue
        real_keys = {_value_key(f, v) for v in f.top_values}
        real_str = [str(v) for v in f.top_values]
        for v in _term_values(leaf):
            if not _term_value_ok(f, v):
                continue  # reported by field_types
            if f.kind == "ip" and isinstance(v, str) and "/" in v:
                continue  # CIDR is not a stored value
            if _value_key(f, v) not in real_keys:
                sugg = ", ".join(_fmt(s) for s in _suggest(str(v), real_str))
                problems.append(f"{f.name}: {_fmt(v)} is not a value in the data; closest: {sugg}")
    if problems:
        return Check(name="known_values", passed=False, detail="; ".join(problems))
    return Check(name="known_values", passed=True, detail="ok")


def _check_window(
    q: GeneratedQuery, cfg: IndexConfig, loaded_span: tuple[datetime, datetime] | None
) -> list[Check]:
    tr = q.time_range
    gte = _utc(tr.gte) if tr and tr.gte else None
    lte = _utc(tr.lte) if tr and tr.lte else None
    checks: list[Check] = []

    present = gte is not None and lte is not None
    checks.append(
        Check(
            name="time_window_present",
            passed=present,
            detail="ok" if present else "The query has no complete time window (both bounds).",
        )
    )

    valid = gte is None or lte is None or gte <= lte
    checks.append(
        Check(
            name="time_window_valid",
            passed=valid,
            detail="ok" if valid else "The window start is after its end.",
        )
    )

    max_days = cfg.policy.max_window_days
    too_long = gte is not None and lte is not None and (lte - gte) > timedelta(days=max_days)
    checks.append(
        Check(
            name="time_window_max",
            passed=not too_long,
            detail="ok" if not too_long else f"The window is longer than {max_days} days.",
        )
    )

    if loaded_span is not None:
        # What is actually in the index: [first, last] document time, both inclusive.
        start, last = _utc(loaded_span[0]), _utc(loaded_span[1])
        overlaps = (gte is None or gte <= last) and (lte is None or lte >= start)
        covers = f"{start:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M}"
    else:
        # Configured span is half-open: [start, end). Window bounds are inclusive.
        start, end = _utc(cfg.data_span[0]), _utc(cfg.data_span[1])
        overlaps = (gte is None or gte < end) and (lte is None or lte >= start)
        covers = f"{start.date()} to {(end - timedelta(microseconds=1)).date()}"
    checks.append(
        Check(
            name="time_window_overlaps_data",
            passed=overlaps,
            detail="ok"
            if overlaps
            else f"Data covers {covers} (UTC); the requested window does not overlap it.",
        )
    )
    return checks


def _check_size(q: GeneratedQuery, cfg: IndexConfig) -> Check:
    cap = cfg.policy.max_size
    if q.size is None or q.size <= cap:
        return Check(name="size_cap", passed=True, detail="ok")
    return Check(name="size_cap", passed=False, detail=f"size {q.size} exceeds the cap of {cap}.")


def validate_query(q: GeneratedQuery, profile: IndexProfile, cfg: IndexConfig) -> PolicyReport:
    """Run every policy check and report each by name, always in the same order.

    ``q.time_range`` is read as given: the caller applies ``apply_default_window`` first.
    ``time_window_present`` fails when the range is missing or has an open bound; the
    ``valid``, ``max`` and ``overlaps`` checks evaluate whichever bounds exist and pass when
    they cannot apply. ``overlaps`` compares against the data actually loaded
    (``profile.time_span``) when known, else against ``cfg.data_span``. A field that fails
    ``fields_known`` is skipped by ``field_types`` and ``known_values`` so it is reported once.
    """
    checks = [
        _check_fields_known(q, profile),
        _check_field_types(q, profile),
        _check_known_values(q, profile),
        *_check_window(q, cfg, profile.time_span),
        _check_size(q, cfg),
    ]
    return PolicyReport(checks=checks)
