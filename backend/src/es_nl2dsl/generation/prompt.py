"""Prompt for the query-generation model: index description, field catalog and rules."""

from __future__ import annotations

from datetime import UTC, datetime

from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.schema.profile import FieldInfo, IndexProfile


def _field_line(f: FieldInfo, cfg: IndexConfig) -> str:
    line = f"- {f.name} ({f.kind})"
    note = cfg.field_notes.get(f.name)
    if note:
        line += f": {note}"
    if f.top_values:
        # Only an enumerable field's list is complete; say so for the others.
        label = "values" if f.enumerable else "top values"
        line += f"; {label}: " + ", ".join(str(v) for v in f.top_values)
    return line


def _local_time_rule(cfg: IndexConfig) -> str:
    offset = cfg.local_offset()
    if offset is None:
        return ""
    nine_local_in_utc = datetime(2000, 1, 1, 9, tzinfo=UTC) - offset
    return (
        f"Analysts usually mean capture-local time (UTC{cfg.local_utc_offset}) when they say "
        "morning/afternoon or give clock times without a zone; convert to UTC for time_range "
        f"(for example, 09:00 local is {nine_local_in_utc:%H:%M} UTC).\n"
    )


def build_messages(question: str, profile: IndexProfile, cfg: IndexConfig) -> list[dict[str, str]]:
    now = cfg.reference_now.astimezone(UTC)
    catalog = "\n".join(_field_line(f, cfg) for f in profile.fields)
    local_rule = _local_time_rule(cfg)
    system = f"""\
You turn an analyst's question about the Elasticsearch index "{cfg.name}" into a JSON query.

About the index: {cfg.description}

Fields (name (kind): note; values). Use only these field names. Where a field lists values \
as "values", those are all of its values; "top values" are only the most frequent ones.
{catalog}

The current date for this dataset is {now:%A %d %B %Y %H:%M} UTC. \
Resolve relative times like 'yesterday' against it.
{local_rule}Leave time_range null if the question gives no time; \
the system will apply the full data range.
If the question cannot be answered from these fields, set abstain=true \
and explain in abstain_reason.

Output rules:
- Put conditions that must all hold in `filter`.
- For "or", put the alternatives in `should` and set `minimum_should_match` (1 for "any of").
- Write IP ranges as CIDR (for example 192.168.10.0/24) in a `term` filter on an ip field.
- Write timestamps in UTC, ISO-8601, with a trailing Z.
- Reply with the JSON object only."""
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": question},
    ]
