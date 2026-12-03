"""Dataset check: every gold query must pass ``validate_query`` and match 1..max_hits docs.

Run before any benchmark (``es-nl2dsl bench check``) so a bad gold query is caught as a
dataset error instead of silently scoring models against it. Uses the reader client.
"""

from __future__ import annotations

from elasticsearch import ApiError, AsyncElasticsearch, TransportError
from pydantic import BaseModel

from es_nl2dsl.config import Settings
from es_nl2dsl.dsl.compile import to_es
from es_nl2dsl.eval.dataset import BenchItem, ExpectedOutcome
from es_nl2dsl.generation.pipeline import ProfileSource
from es_nl2dsl.guardrails.policy import apply_default_window, validate_query
from es_nl2dsl.indices import load_index_config


class CheckRow(BaseModel):
    item_id: str
    expected_outcome: ExpectedOutcome
    passed: bool
    hits: int | None
    detail: str


async def check_items(
    items: list[BenchItem],
    es: AsyncElasticsearch,
    profiles: ProfileSource,
    settings: Settings,
    max_hits: int = 10000,
) -> list[CheckRow]:
    """One row per item. Abstain items pass (there is no gold query to check). An
    Elasticsearch error on one item becomes a failed row, so every item is reported."""
    rows: list[CheckRow] = []
    for item in items:
        if item.gold is None:
            rows.append(
                CheckRow(
                    item_id=item.id,
                    expected_outcome=item.expected_outcome,
                    passed=True,
                    hits=None,
                    detail="abstain item (no gold query)",
                )
            )
            continue
        cfg = load_index_config(item.index, settings)
        gold, _ = apply_default_window(item.gold, cfg)
        try:
            report = validate_query(gold, await profiles.get(cfg), cfg)
            hits: int | None = None
            if report.passed:
                query = to_es(gold, cfg)["query"]
                hits = int((await es.count(index=item.index, query=query))["count"])
        except (ApiError, TransportError) as e:
            rows.append(
                CheckRow(
                    item_id=item.id,
                    expected_outcome=item.expected_outcome,
                    passed=False,
                    hits=None,
                    detail=f"elasticsearch error: {type(e).__name__}: {e}",
                )
            )
            continue
        if not report.passed:
            failed = "; ".join(f"{c.name}: {c.detail}" for c in report.checks if not c.passed)
            rows.append(
                CheckRow(
                    item_id=item.id,
                    expected_outcome=item.expected_outcome,
                    passed=False,
                    hits=None,
                    detail=f"policy: {failed}",
                )
            )
            continue
        assert hits is not None
        ok = 1 <= hits <= max_hits
        detail = "ok" if ok else f"hits must be between 1 and {max_hits:,}"
        rows.append(
            CheckRow(
                item_id=item.id,
                expected_outcome=item.expected_outcome,
                passed=ok,
                hits=hits,
                detail=detail,
            )
        )
    return rows
