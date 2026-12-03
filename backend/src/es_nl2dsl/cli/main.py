from __future__ import annotations

import asyncio
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Annotated

import typer
from elasticsearch import AsyncElasticsearch
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table
from rich.text import Text

from es_nl2dsl import __version__
from es_nl2dsl.cli.render import render_result
from es_nl2dsl.config import README_PATH, REPO_DIR, get_settings, resolve_data_dir
from es_nl2dsl.es.client import MissingAdminPasswordError, make_client
from es_nl2dsl.es.setup import CIC_TEMPLATE, ensure_setup
from es_nl2dsl.eval.check import CheckRow, check_items
from es_nl2dsl.eval.dataset import BenchItem, DatasetError, SplitChoice, load_items, select_split
from es_nl2dsl.eval.report import (
    read_run,
    readme_blockers,
    summarize,
    update_readme_table,
    write_report,
)
from es_nl2dsl.eval.runner import (
    ItemResult,
    RunConfig,
    git_is_dirty,
    git_short_sha,
    run_benchmark,
)
from es_nl2dsl.generation.pipeline import (
    GenerationResult,
    Pipeline,
    UnknownIndexError,
    UnknownModelError,
)
from es_nl2dsl.indices import list_index_configs, load_index_config
from es_nl2dsl.ingest.cic import IngestStats, MalformedRowError, ingest_csv
from es_nl2dsl.ingest.fixture import generate_fixture
from es_nl2dsl.llm.models import load_models
from es_nl2dsl.llm.openai_compat import aclose_clients
from es_nl2dsl.logging import setup_logging
from es_nl2dsl.schema.profile import ProfileCache

app = typer.Typer(help="es-nl2dsl command line interface.", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


async def _setup() -> list[str]:
    settings = get_settings()
    es = make_client(settings, "admin")
    try:
        return await ensure_setup(es, settings, list_index_configs(settings))
    finally:
        await es.close()


@contextmanager
def _admin_required() -> Generator[None]:
    """Turn a missing admin password into a one-line message and exit code 2."""
    try:
        yield
    except MissingAdminPasswordError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(code=2) from e


@app.command()
def setup() -> None:
    """Create or update the read-only Elasticsearch role and user, and the CIC index template."""
    setup_logging()
    with _settings_required(), _admin_required():
        lines = asyncio.run(_setup())
    for line in lines:
        typer.echo(line)


ingest_app = typer.Typer(help="Load datasets into Elasticsearch.", no_args_is_help=True)
app.add_typer(ingest_app, name="ingest")


async def _ingest(paths: list[Path], index: str) -> IngestStats:
    settings = get_settings()
    es: AsyncElasticsearch = make_client(settings, "admin")
    try:
        if not await es.indices.exists_index_template(name=CIC_TEMPLATE):
            raise typer.BadParameter("index template missing: run `es-nl2dsl setup` first")
        return await ingest_csv(es, paths, index)
    finally:
        await es.close()


def _report(stats: IngestStats) -> None:
    typer.echo(
        f"read={stats.read} indexed={stats.indexed} skipped={stats.skipped} errors={stats.errors}"
    )
    if stats.errors > 0:
        raise typer.Exit(code=1)


def _run_ingest(paths: list[Path], index: str) -> None:
    try:
        with _admin_required():
            stats = asyncio.run(_ingest(paths, index))
    except MalformedRowError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(code=1) from e
    _report(stats)


@ingest_app.command()
def cic(
    csv_files: Annotated[list[Path], typer.Argument(exists=True, dir_okay=False)],
    index: str = "cic-ids2017",
) -> None:
    """Ingest one or more CIC-IDS2017 CSV files."""
    if not fnmatchcase(index, "cic-ids2017*"):
        typer.echo(f"error: --index must match 'cic-ids2017*', got {index!r}", err=True)
        raise typer.Exit(code=2)
    setup_logging()
    _run_ingest(csv_files, index)


async def _doc_count(index: str) -> int:
    """Documents in ``index`` (0 when it does not exist yet)."""
    es = make_client(get_settings(), "admin")
    try:
        if not await es.indices.exists(index=index):
            return 0
        return int((await es.count(index=index))["count"])
    finally:
        await es.close()


async def _delete_index(index: str) -> None:
    es = make_client(get_settings(), "admin")
    try:
        await es.indices.delete(index=index, ignore_unavailable=True)
    finally:
        await es.close()


@ingest_app.command()
def fixture(
    regenerate: bool = typer.Option(False, help="Regenerate the synthetic CSV first."),
    no_ingest: bool = typer.Option(False, help="Skip Elasticsearch; only write the CSV."),
    replace: bool = typer.Option(
        False, help="Delete and recreate cic-ids2017 first (destroys existing data)."
    ),
    yes: bool = typer.Option(False, "--yes", help="Do not ask for confirmation with --replace."),
) -> None:
    """Ingest the synthetic fixture into cic-ids2017 (refuses a non-empty index)."""
    setup_logging()
    index = "cic-ids2017"
    path = resolve_data_dir() / "fixtures" / "cic_fixture.csv"
    if regenerate:
        generate_fixture(path)
        typer.echo(f"wrote {path}")
    if no_ingest:
        return
    with _admin_required():
        existing = asyncio.run(_doc_count(index))
    if replace:
        if existing > 0 and not yes:
            typer.confirm(
                f"Delete index {index} ({existing} documents) and load the fixture?", abort=True
            )
        with _admin_required():
            asyncio.run(_delete_index(index))
    elif existing > 0:
        typer.echo(
            f"error: Index {index} already has {existing} documents; refusing to mix fixture "
            "rows into it. Use --replace to delete and recreate it (destroys existing data).",
            err=True,
        )
        raise typer.Exit(code=2)
    _run_ingest([path], index)


@contextmanager
def _settings_required() -> Generator[None]:
    """Turn invalid settings (e.g. a missing reader password) into exit code 2."""
    try:
        yield
    except ValidationError as e:
        names = ", ".join(str(err["loc"][0]).upper() for err in e.errors() if err["loc"])
        typer.echo(f"error: invalid settings ({names}); check the .env file", err=True)
        raise typer.Exit(code=2) from e


async def _ask(question: str, index: str, model: str, size: int) -> GenerationResult:
    settings = get_settings()
    es = make_client(settings, "reader")
    try:
        pipeline = Pipeline(es, ProfileCache(es), settings)
        return await pipeline.run(question, index, model, size=size)
    finally:
        await es.close()
        await aclose_clients()


@app.command()
def ask(
    question: str,
    index: str = "cic-ids2017",
    model: str = "deepseek",
    json_output: Annotated[
        bool, typer.Option("--json", help="Print the full result as JSON.")
    ] = False,
    size: Annotated[int, typer.Option(min=1, help="Default number of hits to fetch.")] = 20,
) -> None:
    """Ask a question about an index. Exit code 0 for ok/abstained, 1 for blocked/failed."""
    setup_logging("WARNING")
    try:
        with _settings_required():
            result = asyncio.run(_ask(question, index, model, size))
    except (UnknownIndexError, UnknownModelError) as e:
        typer.echo(f"error: {e.args[0]}", err=True)
        raise typer.Exit(code=2) from e
    if json_output:
        typer.echo(result.model_dump_json(indent=2))
    else:
        render_result(result, Console())
    if result.status in ("blocked", "failed"):
        raise typer.Exit(code=1)


bench_app = typer.Typer(help="Check questions, run models, write reports.", no_args_is_help=True)
app.add_typer(bench_app, name="bench")


def _load_or_exit(path: Path, code: int) -> list[BenchItem]:
    try:
        return load_items(path)
    except DatasetError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(code=code) from e


async def _bench_check(items: list[BenchItem]) -> list[CheckRow]:
    settings = get_settings()
    es = make_client(settings, "reader")
    try:
        return await check_items(items, es, ProfileCache(es), settings)
    finally:
        await es.close()


@bench_app.command("check")
def bench_check(
    questions: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
) -> None:
    """Check every gold query: passes policy and matches 1-10,000 documents. Exit 1 if not."""
    setup_logging("WARNING")
    items = _load_or_exit(questions, code=1)
    with _settings_required():
        rows = asyncio.run(_bench_check(items))
    table = Table("id", "outcome", "hits", "result", "detail")
    for r in rows:
        hits = "-" if r.hits is None else f"{r.hits:,}"
        result = Text("pass", style="green") if r.passed else Text("FAIL", style="red")
        # Cells are plain text: ES messages such as "no such index [x]" are not rich markup.
        table.add_row(Text(r.item_id), Text(r.expected_outcome), hits, result, Text(r.detail))
    Console().print(table)
    passed = sum(r.passed for r in rows)
    typer.echo(f"{passed}/{len(rows)} passed")
    if passed < len(rows):
        raise typer.Exit(code=1)


async def _bench_run(cfg: RunConfig, items: list[BenchItem], out_dir: Path) -> list[ItemResult]:
    settings = get_settings()
    es = make_client(settings, "reader")
    try:
        pipeline = Pipeline(es, ProfileCache(es), settings)
        return await run_benchmark(cfg, items, pipeline, es, out_dir)
    finally:
        await es.close()
        await aclose_clients()


def _display_path(path: Path) -> str:
    """Repo-relative when inside the repo (stable across machines), else absolute."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_DIR).as_posix()
    except ValueError:
        return resolved.as_posix()


@bench_app.command("run")
def bench_run(
    questions: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    models: Annotated[
        list[str], typer.Option(help="Model id(s); repeat the option or separate with commas.")
    ],
    split: Annotated[SplitChoice, typer.Option()] = "all",
    out_dir: Annotated[
        Path | None, typer.Option(help="Parent directory (default: benchmark/results).")
    ] = None,
) -> None:
    """Run the benchmark. Item failures are results, not errors: exit 0 unless misconfigured."""
    setup_logging()
    items = _load_or_exit(questions, code=2)
    selected = select_split(items, split)
    if not selected:
        typer.echo(f"error: no items in split {split!r}", err=True)
        raise typer.Exit(code=2)
    model_ids = [m.strip() for opt in models for m in opt.split(",") if m.strip()]
    with _settings_required():
        settings = get_settings()
    registry = {m.id: m for m in load_models(settings)}
    unknown = [m for m in model_ids if m not in registry]
    if unknown or not model_ids:
        typer.echo(f"error: unknown model: {', '.join(unknown) or '(none given)'}", err=True)
        raise typer.Exit(code=2)
    for index in dict.fromkeys(i.index for i in selected):
        try:
            load_index_config(index, settings)
        except KeyError as e:
            typer.echo(f"error: unknown index: {index}", err=True)
            raise typer.Exit(code=2) from e

    started = datetime.now(UTC)
    sha = git_short_sha()
    run_id = f"{started:%Y%m%dT%H%M%SZ}-{sha}"
    target = (out_dir or settings.benchmark_dir / "results") / run_id
    cfg = RunConfig(
        run_id=run_id,
        models=model_ids,
        split=split,
        questions_file=_display_path(questions),
        git_sha=sha,
        started_at=started,
        model_configs=[registry[m] for m in model_ids],
        n_expected=len(selected),
        git_dirty=git_is_dirty(),
    )
    try:
        results = asyncio.run(_bench_run(cfg, items, target))
    except FileExistsError as e:
        typer.echo(f"error: run directory already exists: {e.filename}", err=True)
        raise typer.Exit(code=2) from e
    not_ok = sum(r.status != "ok" for r in results)
    scoring_errors = sum(r.scoring_error is not None for r in results)
    gold_errors = sum(r.gold_error is not None for r in results)
    typer.echo(f"{target}")
    typer.echo(
        f"{len(results)} item(s), {not_ok} not ok, {scoring_errors} scoring error(s), "
        f"{gold_errors} gold error(s) "
        "(abstain items included; an over-limit prediction counts as valid but scores 0)"
    )


@bench_app.command("report")
def bench_report(
    run_dir: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    update_readme: Annotated[
        bool, typer.Option("--update-readme", help="Replace the README results table.")
    ] = False,
    readme: Annotated[Path, typer.Option(dir_okay=False)] = README_PATH,
    caption: Annotated[
        str | None,
        typer.Option(help="Text shown above the table (required with --update-readme)."),
    ] = None,
) -> None:
    """Write summary.json and summary.md for a run (and optionally the README table).

    --update-readme refuses (exit 2) unless the run is complete, used no fake model, was
    made from a clean checkout and had no failed gold queries.
    """
    if update_readme and not (caption and caption.strip()):
        typer.echo("error: --update-readme needs --caption describing the run", err=True)
        raise typer.Exit(code=2)
    try:
        cfg, results = read_run(run_dir)
    except FileNotFoundError as e:
        typer.echo(f"error: not a benchmark run directory: {e.filename}", err=True)
        raise typer.Exit(code=2) from e
    path = write_report(run_dir)
    typer.echo(path.read_text(encoding="utf-8"))
    if update_readme:
        assert caption is not None
        blockers = readme_blockers(cfg, results)
        if blockers:
            typer.echo("error: refusing to update the README: " + "; ".join(blockers), err=True)
            raise typer.Exit(code=2)
        try:
            update_readme_table(readme, summarize(results), cfg, caption.strip())
        except ValueError as e:
            typer.echo(f"error: {e}", err=True)
            raise typer.Exit(code=1) from e
        typer.echo(f"updated {readme}")


@app.command()
def serve(
    host: str = "127.0.0.1",
    port: int = 8000,
    reload: Annotated[bool, typer.Option(help="Auto-reload on code changes.")] = False,
) -> None:
    """Run the HTTP API."""
    import uvicorn

    setup_logging()
    uvicorn.run("es_nl2dsl.api.app:create_app", factory=True, host=host, port=port, reload=reload)
