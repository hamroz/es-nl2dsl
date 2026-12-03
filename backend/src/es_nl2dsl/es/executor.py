"""Read-only query execution. Always called with the reader client."""

from __future__ import annotations

import logging
from typing import Any

from elasticsearch import AsyncElasticsearch
from pydantic import BaseModel

from es_nl2dsl.guardrails.policy import Check
from es_nl2dsl.indices import PolicyConfig

logger = logging.getLogger(__name__)

_PAGE_SIZE = 1000


class ExecutionResult(BaseModel):
    total: int
    hits: list[dict[str, Any]]
    took_ms: int
    checks: list[Check]
    blocked: bool


async def execute(
    es: AsyncElasticsearch,
    index: str,
    es_query: dict[str, Any],
    policy: PolicyConfig,
    timeout_s: float = 10.0,
) -> ExecutionResult:
    """Run a compiled query. Elasticsearch errors propagate to the caller unchanged."""
    client = es.options(request_timeout=timeout_s)
    checks: list[Check] = []

    if es_query.get("size", 10) > 0:
        count_resp = await client.count(index=index, query=es_query.get("query", {"match_all": {}}))
        n = int(count_resp["count"])
        if n > policy.max_hits:
            detail = (
                f"Matches {n:,} documents (limit {policy.max_hits:,}). "
                "Narrow the time window or filters."
            )
            checks.append(Check(name="hit_count_cap", passed=False, detail=detail))
            return ExecutionResult(total=n, hits=[], took_ms=0, checks=checks, blocked=True)
        checks.append(
            Check(
                name="hit_count_cap",
                passed=True,
                detail=f"Matches {n:,} documents (limit {policy.max_hits:,}).",
            )
        )

    # the client names the `_source` body key `source`; the rest map 1:1
    body = {("source" if k == "_source" else k): v for k, v in es_query.items() if k != "timeout"}
    resp = await client.search(
        index=index,
        track_total_hits=True,
        timeout=f"{int(timeout_s * 1000)}ms",
        **body,
    )
    if resp.get("timed_out"):
        checks.append(
            Check(
                name="search_timeout",
                passed=False,
                detail=f"Search timed out after {timeout_s:g}s; results are partial.",
            )
        )
    hits = [{"_id": h["_id"], "_source": h.get("_source")} for h in resp["hits"]["hits"]]
    return ExecutionResult(
        total=int(resp["hits"]["total"]["value"]),
        hits=hits,
        took_ms=int(resp["took"]),
        checks=checks,
        blocked=False,
    )


async def fetch_all_ids(
    es: AsyncElasticsearch,
    index: str,
    es_query: dict[str, Any],
    limit: int = 10000,
) -> set[str]:
    """Return every matching `_id` (ignores size/sort/from). Raises ValueError above `limit`."""
    query = es_query.get("query", {"match_all": {}})
    n = int((await es.count(index=index, query=query))["count"])
    if n > limit:
        raise ValueError(f"{index}: {n} matches exceed limit {limit}")

    ids: set[str] = set()
    pit = await es.open_point_in_time(index=index, keep_alive="1m")
    pit_id: str = pit["id"]
    try:
        search_after: list[Any] | None = None
        while True:
            resp = await es.search(
                query=query,
                size=_PAGE_SIZE,
                source=False,
                sort=[{"_shard_doc": "asc"}],
                pit={"id": pit_id, "keep_alive": "1m"},
                track_total_hits=False,
                search_after=search_after,
            )
            pit_id = resp.get("pit_id", pit_id)  # ES may rotate the PIT id between requests
            page = resp["hits"]["hits"]
            ids.update(h["_id"] for h in page)
            if len(page) < _PAGE_SIZE:
                break
            search_after = page[-1]["sort"]
    finally:
        try:
            await es.close_point_in_time(id=pit_id)
        except Exception:
            # never mask an exception raised while paging
            logger.warning("failed to close point-in-time", exc_info=True)
    return ids
