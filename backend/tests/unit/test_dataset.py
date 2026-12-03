from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from es_nl2dsl.eval.dataset import DatasetError, load_items, select_split


def _gold() -> dict[str, Any]:
    return {
        "reasoning": "",
        "abstain": False,
        "abstain_reason": None,
        "time_range": None,
        "where": {
            "filter": [{"kind": "term", "field": "attack_type", "value": "Bot"}],
            "should": [],
            "must_not": [],
            "minimum_should_match": None,
        },
        "size": None,
        "sort": [],
        "fields": None,
    }


def _item(item_id: str = "s-1", **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": item_id,
        "question": "Show bot traffic",
        "index": "cic-ids2017",
        "category": "attack_type",
        "difficulty": "easy",
        "expected_outcome": "answer",
        "split": "dev",
        "gold": _gold(),
    }
    base.update(kw)
    return base


def _write(tmp_path: Path, rows: list[dict[str, Any]], blank_lines: bool = False) -> Path:
    p = tmp_path / "q.jsonl"
    sep = "\n\n" if blank_lines else "\n"
    p.write_text(sep.join(json.dumps(r) for r in rows) + "\n")
    return p


def test_load_items_reads_valid_file(tmp_path: Path) -> None:
    abstain = _item("s-2", expected_outcome="abstain", gold=None)
    items = load_items(_write(tmp_path, [_item(), abstain], blank_lines=True))
    assert [i.id for i in items] == ["s-1", "s-2"]
    assert items[0].gold is not None and items[0].gold.where.filter[0].kind == "term"
    assert items[1].gold is None


def test_load_items_rejects_duplicate_ids(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="duplicate id 's-1'"):
        load_items(_write(tmp_path, [_item(), _item()]))


def test_load_items_requires_gold_for_answer(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="line 1"):
        load_items(_write(tmp_path, [_item(gold=None)]))


def test_load_items_rejects_gold_on_abstain(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="line 1"):
        load_items(_write(tmp_path, [_item(expected_outcome="abstain")]))


def test_load_items_rejects_abstaining_gold(tmp_path: Path) -> None:
    gold = {**_gold(), "abstain": True, "abstain_reason": "x"}
    with pytest.raises(DatasetError, match="line 1"):
        load_items(_write(tmp_path, [_item(gold=gold)]))


def test_load_items_rejects_unknown_keys_and_bad_json(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="line 1"):
        load_items(_write(tmp_path, [_item(extra="x")]))
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(_item()) + "\n{not json\n")
    with pytest.raises(DatasetError, match="line 2"):
        load_items(bad)


def test_load_items_rejects_empty_file(tmp_path: Path) -> None:
    p = tmp_path / "empty.jsonl"
    p.write_text("\n")
    with pytest.raises(DatasetError, match="no items"):
        load_items(p)


def test_select_split(tmp_path: Path) -> None:
    items = load_items(_write(tmp_path, [_item("a"), _item("b", split="test")]))
    assert [i.id for i in select_split(items, "dev")] == ["a"]
    assert [i.id for i in select_split(items, "test")] == ["b"]
    assert [i.id for i in select_split(items, "all")] == ["a", "b"]
