"""Terminal rendering of a ``GenerationResult`` for ``es-nl2dsl ask``."""

from __future__ import annotations

import json

from rich.console import Console
from rich.table import Table
from rich.text import Text

from es_nl2dsl.generation.pipeline import GenerationResult

MAX_HITS_SHOWN = 10
_STYLE = {"ok": "green", "abstained": "yellow", "blocked": "red", "failed": "red"}


def render_result(result: GenerationResult, console: Console) -> None:
    style = _STYLE[result.status]
    where = f" (stage: {result.stage})" if result.stage else ""
    console.print(f"[bold {style}]status: {result.status}[/]{where}")
    if result.error:
        console.print(f"error: {result.error}", markup=False, soft_wrap=True)
    if result.ir is not None and result.ir.abstain:
        console.print(f"abstain reason: {result.ir.abstain_reason}", markup=False, soft_wrap=True)
    if result.llm is not None:
        console.print(
            f"model: {result.model_id} ({result.llm.model}, provider: {result.llm.provider})",
            markup=False,
            soft_wrap=True,
        )
    if result.default_window_applied:
        console.print("note: no complete time range was given; the default window was applied")

    if result.checks:
        table = Table("check", "result", "detail", title="Checks")
        for c in result.checks:
            table.add_row(
                Text(c.name),
                Text("pass", style="green") if c.passed else Text("FAIL", style="red"),
                Text(c.detail),
            )
        console.print(table)

    if result.es_query is not None:
        console.print("Elasticsearch query:")
        console.print(
            json.dumps(result.es_query, indent=2), markup=False, highlight=False, soft_wrap=True
        )

    ex = result.execution
    if ex is not None and not ex.blocked:
        console.print(f"total: {ex.total} (took {ex.took_ms} ms)", markup=False)
        shown = ex.hits[:MAX_HITS_SHOWN]
        for hit in shown:
            line = json.dumps(hit.get("_source"), default=str)
            console.print(line, markup=False, highlight=False, soft_wrap=True)
        if ex.total > len(shown):
            console.print(f"... showing {len(shown)} of {ex.total}", markup=False)
    elif ex is not None:
        console.print(f"matched {ex.total} documents; not run", markup=False)
    console.print(f"total time: {result.timings.total_ms:.0f} ms", markup=False)
