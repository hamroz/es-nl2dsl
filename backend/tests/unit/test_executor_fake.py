from __future__ import annotations

from typing import Any, cast

import pytest
from elasticsearch import AsyncElasticsearch

from es_nl2dsl.es import executor
from es_nl2dsl.es.executor import execute, fetch_all_ids
from es_nl2dsl.indices import PolicyConfig


class FakeES:
    def __init__(self, count: int = 1, pages: list[Any] | None = None) -> None:
        self._count = count
        self.pages = list(pages or [])
        self.search_calls: list[dict[str, Any]] = []
        self.closed: list[str] = []
        self.close_error: Exception | None = None

    def options(self, **_: Any) -> FakeES:
        return self

    async def count(self, **_: Any) -> dict[str, int]:
        return {"count": self._count}

    async def open_point_in_time(self, **_: Any) -> dict[str, str]:
        return {"id": "pit0"}

    async def search(self, **kwargs: Any) -> dict[str, Any]:
        self.search_calls.append(kwargs)
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return cast(dict[str, Any], page)

    async def close_point_in_time(self, id: str) -> None:
        self.closed.append(id)
        if self.close_error:
            raise self.close_error


def _es(fake: FakeES) -> AsyncElasticsearch:
    return cast(AsyncElasticsearch, fake)


def _page(n: int, start: int, pit_id: str) -> dict[str, Any]:
    hits = [{"_id": f"d{i}", "sort": [i]} for i in range(start, start + n)]
    return {"pit_id": pit_id, "hits": {"hits": hits}}


async def test_timed_out_search_flags_check_but_returns_hits() -> None:
    fake = FakeES(
        pages=[
            {
                "timed_out": True,
                "took": 1,
                "hits": {"total": {"value": 1}, "hits": [{"_id": "a", "_source": {"x": 1}}]},
            }
        ]
    )
    res = await execute(_es(fake), "idx", {"query": {"match_all": {}}, "size": 1}, PolicyConfig())
    assert not res.blocked
    assert res.hits == [{"_id": "a", "_source": {"x": 1}}]
    failed = [c for c in res.checks if not c.passed]
    assert [c.name for c in failed] == ["search_timeout"]
    assert fake.search_calls[0]["timeout"] == "10000ms"


async def test_fetch_all_ids_closes_latest_pit_after_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(executor, "_PAGE_SIZE", 2)
    fake = FakeES(count=3, pages=[_page(2, 0, "pit1"), _page(1, 2, "pit2")])
    ids = await fetch_all_ids(_es(fake), "idx", {"query": {"match_all": {}}})
    assert ids == {"d0", "d1", "d2"}
    assert fake.closed == ["pit2"]
    assert fake.search_calls[1]["pit"]["id"] == "pit1"


async def test_fetch_all_ids_closes_latest_pit_after_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(executor, "_PAGE_SIZE", 2)
    fake = FakeES(count=4, pages=[_page(2, 0, "pit1"), RuntimeError("boom")])
    with pytest.raises(RuntimeError, match="boom"):
        await fetch_all_ids(_es(fake), "idx", {"query": {"match_all": {}}})
    assert fake.closed == ["pit1"]


async def test_close_failure_does_not_mask_paging_error() -> None:
    fake = FakeES(count=4, pages=[RuntimeError("boom")])
    fake.close_error = ConnectionError("close failed")
    with pytest.raises(RuntimeError, match="boom"):
        await fetch_all_ids(_es(fake), "idx", {"query": {"match_all": {}}})
    assert fake.closed == ["pit0"]
