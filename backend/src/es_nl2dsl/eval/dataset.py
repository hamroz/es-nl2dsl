"""Benchmark items: one question per JSONL line, with its gold answer in the model's own IR.

Storing gold as a ``GeneratedQuery`` means every gold query goes through
``apply_default_window``, ``validate_query`` and ``to_es`` exactly like a prediction does.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from es_nl2dsl.dsl.ir import GeneratedQuery

Split = Literal["dev", "test"]
SplitChoice = Literal["dev", "test", "all"]
ExpectedOutcome = Literal["answer", "abstain"]


class DatasetError(ValueError):
    """The questions file is malformed; the message names the line or item."""


class BenchItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    question: str
    index: str
    category: str
    difficulty: Literal["easy", "medium", "hard"]
    expected_outcome: ExpectedOutcome
    split: Split
    gold: GeneratedQuery | None

    @model_validator(mode="after")
    def _gold_matches_outcome(self) -> BenchItem:
        if self.expected_outcome == "answer":
            if self.gold is None:
                raise ValueError("an 'answer' item needs a gold query")
            if self.gold.abstain:
                raise ValueError("a gold query must not abstain")
        elif self.gold is not None:
            raise ValueError("an 'abstain' item must have gold: null")
        return self


def load_items(path: Path) -> list[BenchItem]:
    """Parse a JSONL questions file. Blank lines are skipped; ids must be unique."""
    items: list[BenchItem] = []
    seen: set[str] = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = BenchItem.model_validate_json(line)
        except ValidationError as e:
            first = e.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "item"
            raise DatasetError(f"{path.name} line {lineno}: {where}: {first['msg']}") from e
        if item.id in seen:
            raise DatasetError(f"{path.name} line {lineno}: duplicate id {item.id!r}")
        seen.add(item.id)
        items.append(item)
    if not items:
        raise DatasetError(f"{path.name}: no items")
    return items


def select_split(items: list[BenchItem], split: SplitChoice) -> list[BenchItem]:
    return [i for i in items if split == "all" or i.split == split]
