"""Summaries of a benchmark run: ``summary.json``, ``summary.md`` and the README table.

Metric definitions, per model:

- ``n``: every result (answer and abstain items); ``n_answer``/``n_abstain`` split it.
- ``valid_rate``: share of **answer** items with status ``ok``.
- ``exact_rate``, ``f1``, ``jaccard``, ``structure_match_rate``: means over **answer** items,
  where every non-``ok`` outcome counts as 0 (failures are never dropped).
- ``abstain_precision``: of the items the model abstained on, the share that were abstain
  items (correct abstentions / all abstentions). None when the model never abstained.
- ``abstain_recall``: of the abstain items, the share the model abstained on. None when the
  run has no abstain items.
- ``n_scoring_errors``: results whose scoring failed (``ItemResult.scoring_error``), e.g. a
  prediction matching more than 10,000 documents. Such a prediction has status ``ok``, so it
  counts as valid in ``valid_rate``, but it scores 0.
- ``p50_latency_ms``/``p95_latency_ms``: nearest-rank percentiles of ``timings.total_ms``.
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
    """Markdown table, one row per model. Rates are percentages; F1/Jaccard are 0 to 1."""
    head = (
        "| model | n | valid | exact | F1 | Jaccard | structure | abstain P | abstain R "
        "| scoring errors | p50 ms | p95 ms | cost USD |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n"
    )
    rows = [
        f"| {model} | {s['n']} | {_pct(s['valid_rate'])} | {_pct(s['exact_rate'])} "
        f"| {_num(s['f1'])} | {_num(s['jaccard'])} | {_pct(s['structure_match_rate'])} "
        f"| {_pct(s['abstain_precision'])} | {_pct(s['abstain_recall'])} "
        f"| {s['n_scoring_errors']} | {_num(s['p50_latency_ms'], '.0f')} "
        f"| {_num(s['p95_latency_ms'], '.0f')} | {_num(s['total_cost_usd'], '.4f')} |"
        for model, s in summary.items()
    ]
    return head + "\n".join(rows) + "\n"


FOOTER = (
    "\n- Failures, blocks and wrong abstentions on answerable questions score 0; "
    "none are dropped.\n"
    "- Abstain items are left out of exact/F1/Jaccard/structure.\n"
    "- Abstain P (precision): correct abstentions / all abstentions. "
    "Abstain R (recall): abstain items abstained on / abstain items. "
    "n/a when undefined (no abstentions, or no abstain items).\n"
    "- A prediction that matches more than 10,000 documents counts as valid but scores 0 "
    "(listed under scoring errors).\n"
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
        "started_at": cfg.started_at.isoformat(),
        "models": summary,
    }
    (run_dir / "summary.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    md = (
        f"# Benchmark run {cfg.run_id}\n\n"
        f"- Questions: `{cfg.questions_file}` (split: {cfg.split})\n"
        f"- Commit: `{cfg.git_sha}`\n"
        f"- Started: {cfg.started_at.isoformat()}\n\n" + render_table(summary) + FOOTER
    )
    path = run_dir / "summary.md"
    path.write_text(md, encoding="utf-8")
    return path


def update_readme_table(
    readme: Path, summary: dict[str, dict[str, Any]], run_id: str, caption: str | None = None
) -> None:
    """Replace the text between the results markers with this run's table."""
    text = readme.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.DOTALL)
    if not pattern.search(text):
        raise ValueError(f"{readme}: results markers {START} ... {END} not found")
    parts = [caption] if caption else []
    parts.append(f"Run `{run_id}`.")
    block = f"{START}\n{' '.join(parts)}\n\n{render_table(summary)}{END}"
    readme.write_text(pattern.sub(lambda _: block, text, count=1), encoding="utf-8")
