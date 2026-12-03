"""Summaries of a benchmark run: ``summary.json``, ``summary.md`` and the README table.

Metric definitions, per model:

- ``n``: every result (answer and abstain items); ``n_answer``/``n_abstain`` split it.
- ``valid_rate``: share of **answer** items with status ``ok``.
- ``exact_rate``, ``precision``, ``recall``, ``f1``, ``jaccard``, ``structure_match_rate``:
  means over **answer** items, where every non-``ok`` outcome counts as 0 (failures are never
  dropped).
- ``abstain_precision``: of the items the model abstained on, the share that were abstain
  items (correct abstentions / all abstentions). None when the model never abstained.
- ``abstain_recall``: of the abstain items, the share the model abstained on. None when the
  run has no abstain items.
- ``n_scoring_errors``: results whose scoring failed (``ItemResult.scoring_error``), e.g. a
  prediction matching more than 10,000 documents. Such a prediction has status ``ok``, so it
  counts as valid in ``valid_rate``, but it scores 0.
- ``n_gold_errors``: results whose gold query could not be fetched (``ItemResult.gold_error``).
  They score 0 but are not the model's fault, so they are not scoring errors; a run with any
  is never written to the README (``readme_blockers``).
- ``p50_latency_ms``/``p95_latency_ms``: nearest-rank percentiles of ``timings.total_ms``. The
  benchmark runs with ``execute=False``, so this is the model call plus validation and
  excludes running the query in Elasticsearch.
- ``total_cost_usd`` and token totals: sums over results that report them; None if none do.

A rate whose denominator is 0 is None (shown as "n/a" in tables).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from es_nl2dsl.eval.metrics import percentile
from es_nl2dsl.eval.runner import ItemResult, RunConfig
from es_nl2dsl.llm.models import ModelConfig

START = "<!-- results:start -->"
END = "<!-- results:end -->"


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _ratio(num: int, den: int) -> float | None:
    return num / den if den else None


def _total(values: list[float | int | None]) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _summarize_model(rs: list[ItemResult]) -> dict[str, Any]:
    answer = [r for r in rs if r.expected_outcome == "answer"]
    abstain_items = [r for r in rs if r.expected_outcome == "abstain"]
    scored = [r.scores for r in answer if r.scores is not None]
    abstained = [r for r in rs if r.status == "abstained"]
    latencies = [r.latency_ms for r in rs]
    return {
        "n": len(rs),
        "n_answer": len(answer),
        "n_abstain": len(abstain_items),
        "valid_rate": _ratio(sum(r.status == "ok" for r in answer), len(answer)),
        "exact_rate": _mean([float(s.exact) for s in scored]),
        "precision": _mean([s.precision for s in scored]),
        "recall": _mean([s.recall for s in scored]),
        "f1": _mean([s.f1 for s in scored]),
        "jaccard": _mean([s.jaccard for s in scored]),
        "structure_match_rate": _mean([float(bool(r.structure_match)) for r in answer]),
        "abstain_recall": _ratio(
            sum(r.status == "abstained" for r in abstain_items), len(abstain_items)
        ),
        "abstain_precision": _ratio(
            sum(r.expected_outcome == "abstain" for r in abstained), len(abstained)
        ),
        "n_scoring_errors": sum(r.scoring_error is not None for r in rs),
        "n_gold_errors": sum(r.gold_error is not None for r in rs),
        "p50_latency_ms": percentile(latencies, 50),
        "p95_latency_ms": percentile(latencies, 95),
        "prompt_tokens": _total([r.prompt_tokens for r in rs]),
        "completion_tokens": _total([r.completion_tokens for r in rs]),
        "total_cost_usd": _total([r.cost_usd for r in rs]),
    }


def summarize(results: list[ItemResult]) -> dict[str, dict[str, Any]]:
    """Per-model metrics keyed by model id, in first-seen order (definitions above)."""
    by_model: dict[str, list[ItemResult]] = {}
    for r in results:
        by_model.setdefault(r.model_id, []).append(r)
    return {model: _summarize_model(rs) for model, rs in by_model.items()}


_NA = "n/a"


def _pct(v: Any) -> str:
    return _NA if v is None else f"{v * 100:.1f}%"


def _num(v: Any, fmt: str = ".3f") -> str:
    return _NA if v is None else format(v, fmt)


def render_table(summary: dict[str, dict[str, Any]]) -> str:
    """Markdown table, one row per model. Rates are percentages; P/R/F1/Jaccard are 0 to 1."""
    head = (
        "| model | n | valid | exact | P | R | F1 | Jaccard | structure | abstain P | abstain R "
        "| scoring errors | gold errors | p50 ms | p95 ms | cost USD |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n"
    )
    rows = [
        f"| {model} | {s['n']} | {_pct(s['valid_rate'])} | {_pct(s['exact_rate'])} "
        f"| {_num(s['precision'])} | {_num(s['recall'])} "
        f"| {_num(s['f1'])} | {_num(s['jaccard'])} | {_pct(s['structure_match_rate'])} "
        f"| {_pct(s['abstain_precision'])} | {_pct(s['abstain_recall'])} "
        f"| {s['n_scoring_errors']} | {s['n_gold_errors']} "
        f"| {_num(s['p50_latency_ms'], '.0f')} "
        f"| {_num(s['p95_latency_ms'], '.0f')} | {_num(s['total_cost_usd'], '.4f')} |"
        for model, s in summary.items()
    ]
    return head + "\n".join(rows) + "\n"


LATENCY_NOTE = (
    "Latency (p50/p95) is the model call plus validation; the benchmark does not run the "
    "queries in Elasticsearch (execute=False), so search time is excluded."
)

FOOTER = (
    "\n- Failures, blocks and wrong abstentions on answerable questions score 0; "
    "none are dropped.\n"
    "- Abstain items are left out of exact/F1/Jaccard/structure.\n"
    "- Abstain P (precision): correct abstentions / all abstentions. "
    "Abstain R (recall): abstain items abstained on / abstain items. "
    "n/a when undefined (no abstentions, or no abstain items).\n"
    "- A prediction that matches more than 10,000 documents counts as valid but scores 0 "
    "(listed under scoring errors).\n"
    "- Gold errors: the gold query itself could not be fetched; the item scores 0 but is not "
    "a model error.\n"
    f"- {LATENCY_NOTE}\n"
)


def read_run(run_dir: Path) -> tuple[RunConfig, list[ItemResult]]:
    """Load ``config.json`` and ``results.jsonl`` (FileNotFoundError if either is missing)."""
    cfg = RunConfig.model_validate_json((run_dir / "config.json").read_text(encoding="utf-8"))
    lines = (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    return cfg, [ItemResult.model_validate_json(line) for line in lines if line.strip()]


def write_report(run_dir: Path) -> Path:
    """Write ``summary.json`` and ``summary.md`` into ``run_dir``; return the ``.md`` path."""
    cfg, results = read_run(run_dir)
    summary = summarize(results)
    doc = {
        "run_id": cfg.run_id,
        "questions_file": cfg.questions_file,
        "split": cfg.split,
        "git_sha": cfg.git_sha,
        "git_dirty": cfg.git_dirty,
        "n_expected": cfg.n_expected,
        "started_at": cfg.started_at.isoformat(),
        "models": summary,
    }
    (run_dir / "summary.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    n = "unknown" if cfg.n_expected is None else str(cfg.n_expected)
    dirty = {None: " (working tree state unknown)", True: " (uncommitted changes)", False: ""}
    md = (
        f"# Benchmark run {cfg.run_id}\n\n"
        f"- Questions: `{cfg.questions_file}` (split: {cfg.split}, {n} per model)\n"
        f"- Commit: `{cfg.git_sha}`{dirty[cfg.git_dirty]}\n"
        f"- Started: {cfg.started_at.isoformat()}\n\n" + render_table(summary) + FOOTER
    )
    path = run_dir / "summary.md"
    path.write_text(md, encoding="utf-8")
    return path


def _fake_models(configs: list[ModelConfig]) -> list[str]:
    return [m.id for m in configs if m.backend == "fake"]


def readme_blockers(cfg: RunConfig, results: list[ItemResult]) -> list[str]:
    """Reasons this run must not be published in the README; empty when it may be.

    A published number must come from a complete run of real models, made from a clean
    checkout at a known commit, whose gold queries could all be fetched.
    """
    reasons: list[str] = []
    if cfg.n_expected is None or cfg.git_dirty is None:
        reasons.append("the run config lacks n_expected/git_dirty (older run or git unavailable)")
    else:
        expected = cfg.n_expected * len(cfg.models)
        if len(results) < expected:
            reasons.append(f"the run is incomplete: {len(results)} of {expected} results")
        if cfg.git_dirty:
            reasons.append("the run was made from a working tree with uncommitted changes")
    if cfg.git_sha == "unknown":
        reasons.append("the run's commit is unknown")
    fake = _fake_models(cfg.model_configs)
    if fake:
        reasons.append(f"model(s) {', '.join(fake)} use the offline fake backend")
    gold_errors = sum(r.gold_error is not None for r in results)
    if gold_errors:
        reasons.append(f"{gold_errors} gold quer{'y' if gold_errors == 1 else 'ies'} failed")
    return reasons


def update_readme_table(
    readme: Path, summary: dict[str, dict[str, Any]], cfg: RunConfig, caption: str
) -> None:
    """Replace the text between the results markers with this run's table.

    The block always names the questions file, split, question count and commit, so the
    caption cannot be the only description of what was measured. Callers check
    ``readme_blockers`` first.
    """
    text = readme.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.DOTALL)
    if not pattern.search(text):
        raise ValueError(f"{readme}: results markers {START} ... {END} not found")
    n = "?" if cfg.n_expected is None else str(cfg.n_expected)
    source = (
        f"Run `{cfg.run_id}`: `{cfg.questions_file}`, split {cfg.split}, {n} questions, "
        f"commit `{cfg.git_sha}`."
    )
    block = f"{START}\n{caption}\n\n{source}\n\n{render_table(summary)}\n{LATENCY_NOTE}\n{END}"
    readme.write_text(pattern.sub(lambda _: block, text, count=1), encoding="utf-8")
