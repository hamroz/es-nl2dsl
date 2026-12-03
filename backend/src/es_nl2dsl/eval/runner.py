"""Benchmark runner: generate each item with each model, score it against its gold query.

Scoring rules (failures score 0 and are never dropped):

- ``answer`` item, status ``ok``: both queries' full ID sets are fetched (``fetch_all_ids``) and
  compared with ``set_scores``; ``structure_match`` compares the normalized ``query`` parts.
  If the prediction's fetch fails (for example it matches more than 10,000 documents) the
  item scores all zeros and the reason is kept in ``scoring_error`` and the raw file.
  If the **gold** fetch fails, the item also scores zeros, but the reason goes to
  ``gold_error`` instead: it is a dataset/cluster problem, not the model's, so it is not
  counted as a scoring error, and ``eval.report`` refuses to publish a run that has any.
- ``answer`` item, any other status (failed, blocked, abstained): all zeros,
  ``structure_match`` False.
- ``abstain_correct``: on an ``abstain`` item it is ``status == "abstained"``. On an
  ``answer`` item it is False when the model abstained (a wrong abstention) and None otherwise,
  so it marks wrong abstentions; ``eval.report`` derives abstain precision and recall.
- ``abstain`` items have ``scores=None`` and ``structure_match=None``: they are left out of the
  F1/Jaccard/structure means and counted only in the abstain metrics.

Items run sequentially (deterministic, and gentle on provider rate limits).
"""

from __future__ import annotations

import json
import logging
import subprocess
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from elasticsearch import ApiError, AsyncElasticsearch, TransportError
from pydantic import BaseModel

from es_nl2dsl.config import Settings
from es_nl2dsl.dsl.compile import to_es
from es_nl2dsl.dsl.normalize import normalize
from es_nl2dsl.es.executor import fetch_all_ids
from es_nl2dsl.eval.dataset import BenchItem, ExpectedOutcome, SplitChoice, select_split
from es_nl2dsl.eval.metrics import ZERO, SetScores, set_scores
from es_nl2dsl.generation.pipeline import GenerationResult, GenerationStatus, Stage
from es_nl2dsl.guardrails.policy import apply_default_window
from es_nl2dsl.indices import load_index_config
from es_nl2dsl.llm.models import ModelConfig

logger = logging.getLogger(__name__)

type IdFetcher = Callable[[AsyncElasticsearch, str, dict[str, Any]], Awaitable[set[str]]]


class BenchPipeline(Protocol):
    @property
    def settings(self) -> Settings: ...

    async def run(
        self, question: str, index: str, model_id: str, execute: bool = True, size: int = 20
    ) -> GenerationResult: ...


class RunConfig(BaseModel):
    run_id: str
    models: list[str]
    split: SplitChoice
    questions_file: str
    git_sha: str
    started_at: datetime
    model_configs: list[ModelConfig]
    # Items selected per model; a complete run has n_expected * len(models) results.
    # None in runs written before these fields existed (such runs are never published).
    n_expected: int | None = None
    git_dirty: bool | None = None  # uncommitted changes when the run started; None: unknown


class ItemResult(BaseModel):
    item_id: str
    model_id: str
    category: str
    expected_outcome: ExpectedOutcome
    status: GenerationStatus
    stage: Stage | None
    scores: SetScores | None
    structure_match: bool | None
    abstain_correct: bool | None
    latency_ms: float  # GenerationResult.timings.total_ms
    prompt_tokens: int | None
    completion_tokens: int | None
    cost_usd: float | None
    provider: str | None
    gold_hits: int | None = None
    pred_hits: int | None = None
    scoring_error: str | None = None
    gold_error: str | None = None


def git_short_sha() -> str:
    """``git rev-parse --short HEAD``, or "unknown" when git or the repo is unavailable."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.stdout.strip() or "unknown"


def git_is_dirty() -> bool | None:
    """True if ``git status --porcelain`` lists any change (untracked files included), None
    when git or the repo is unavailable."""
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() != ""


def gold_es_query(item: BenchItem, settings: Settings) -> dict[str, Any]:
    """The gold query compiled exactly like a prediction (default window, same ``to_es``)."""
    if item.gold is None:
        raise ValueError(f"{item.id}: abstain items have no gold query")
    cfg = load_index_config(item.index, settings)
    return to_es(apply_default_window(item.gold, cfg)[0], cfg)


class _GoldIds(BaseModel):
    ids: set[str] | None
    error: str | None


async def _fetch_gold(
    item: BenchItem, query: dict[str, Any], es: AsyncElasticsearch, fetch_ids: IdFetcher
) -> _GoldIds:
    try:
        return _GoldIds(ids=await fetch_ids(es, item.index, query), error=None)
    except (ValueError, ApiError, TransportError) as e:
        logger.warning("gold query for %s failed: %s", item.id, e)
        return _GoldIds(ids=None, error=f"gold query failed: {e}")


def _usage_fields(result: GenerationResult) -> dict[str, Any]:
    llm = result.llm
    usage = llm.usage if llm is not None else None
    return {
        "prompt_tokens": usage.prompt_tokens if usage is not None else None,
        "completion_tokens": usage.completion_tokens if usage is not None else None,
        "cost_usd": llm.cost_usd if llm is not None else None,
        "provider": llm.provider if llm is not None else None,
    }


async def run_benchmark(
    cfg: RunConfig,
    items: list[BenchItem],
    pipeline: BenchPipeline,
    es_reader: AsyncElasticsearch,
    out_dir: Path,
    *,
    fetch_ids: IdFetcher = fetch_all_ids,
) -> list[ItemResult]:
    """Run every selected item (``cfg.split``) for every model in ``cfg.models``.

    Writes ``config.json`` first, then appends one line to ``results.jsonl`` and writes
    ``raw/<model>/<item>.json`` after each item, so a crash leaves partial results on disk.
    ``out_dir`` must not exist yet (``FileExistsError``), so an earlier run is never
    overwritten. ``UnknownIndexError``/``UnknownModelError`` from the pipeline propagate.
    """
    selected = select_split(items, cfg.split)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(exist_ok=False)
    (out_dir / "config.json").write_text(cfg.model_dump_json(indent=2) + "\n", encoding="utf-8")
    results_path = out_dir / "results.jsonl"
    results_path.write_text("", encoding="utf-8")
    gold_ids: dict[str, _GoldIds] = {}  # fetched once per item, shared by every model
    results: list[ItemResult] = []

    for model_id in cfg.models:
        raw_dir = out_dir / "raw" / model_id
        raw_dir.mkdir(parents=True, exist_ok=True)
        for item in selected:
            gen = await pipeline.run(item.question, item.index, model_id, execute=False)
            scores: SetScores | None = None
            structure: bool | None = None
            abstain_correct: bool | None
            scoring_error: str | None = None
            gold_error: str | None = None
            gold_hits: int | None = None
            pred_hits: int | None = None
            gold_query: dict[str, Any] | None = None

            if item.expected_outcome == "abstain":
                abstain_correct = gen.status == "abstained"
            else:
                abstain_correct = False if gen.status == "abstained" else None
                scores, structure = ZERO, False
                gold_query = gold_es_query(item, pipeline.settings)
                if gen.status == "ok" and gen.es_query is not None:
                    structure = normalize(gen.es_query["query"]) == normalize(gold_query["query"])
                    gold = gold_ids.get(item.id)
                    if gold is None:
                        gold = await _fetch_gold(item, gold_query, es_reader, fetch_ids)
                        gold_ids[item.id] = gold
                    if gold.ids is None:
                        gold_error = gold.error
                    else:
                        gold_hits = len(gold.ids)
                        try:
                            pred_ids = await fetch_ids(es_reader, item.index, gen.es_query)
                        except (ValueError, ApiError, TransportError) as e:
                            scoring_error = f"prediction could not be scored: {e}"
                        else:
                            pred_hits = len(pred_ids)
                            scores = set_scores(gold.ids, pred_ids)

            result = ItemResult(
                item_id=item.id,
                model_id=model_id,
                category=item.category,
                expected_outcome=item.expected_outcome,
                status=gen.status,
                stage=gen.stage,
                scores=scores,
                structure_match=structure,
                abstain_correct=abstain_correct,
                latency_ms=gen.timings.total_ms,
                gold_hits=gold_hits,
                pred_hits=pred_hits,
                scoring_error=scoring_error,
                gold_error=gold_error,
                **_usage_fields(gen),
            )
            raw = {
                "item_id": item.id,
                "model_id": model_id,
                "result": gen.model_dump(mode="json"),
                "gold_es_query": gold_query,
                "gold_hits": gold_hits,
                "pred_hits": pred_hits,
                "scoring_error": scoring_error,
                "gold_error": gold_error,
            }
            (raw_dir / f"{item.id}.json").write_text(
                json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            with results_path.open("a", encoding="utf-8") as f:
                f.write(result.model_dump_json() + "\n")
            logger.info(
                "bench item=%s model=%s status=%s f1=%s",
                item.id,
                model_id,
                gen.status,
                None if scores is None else round(scores.f1, 4),
            )
            results.append(result)
    return results
