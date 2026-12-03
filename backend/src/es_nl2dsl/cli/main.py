from __future__ import annotations

import asyncio
from collections.abc import Generator
from contextlib import contextmanager
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Annotated

import typer
from elasticsearch import AsyncElasticsearch
from pydantic import ValidationError
from rich.console import Console

from es_nl2dsl import __version__
from es_nl2dsl.cli.render import render_result
from es_nl2dsl.config import get_settings, resolve_data_dir
from es_nl2dsl.es.client import MissingAdminPasswordError, make_client
from es_nl2dsl.es.setup import CIC_TEMPLATE, ensure_setup
from es_nl2dsl.generation.pipeline import (
    GenerationResult,
    Pipeline,
    UnknownIndexError,
    UnknownModelError,
)
from es_nl2dsl.indices import list_index_configs
from es_nl2dsl.ingest.cic import IngestStats, MalformedRowError, ingest_csv
from es_nl2dsl.ingest.fixture import generate_fixture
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
    """Create or update the read-only Elasticsearch role and user."""
    setup_logging()
    with _admin_required():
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
        result = asyncio.run(_ask(question, index, model, size))
    except (UnknownIndexError, UnknownModelError) as e:
        typer.echo(f"error: {e.args[0]}", err=True)
        raise typer.Exit(code=2) from e
    except ValidationError as e:  # invalid settings, e.g. missing ES passwords
        names = ", ".join(str(err["loc"][0]).upper() for err in e.errors() if err["loc"])
        typer.echo(f"error: invalid settings ({names}); check the .env file", err=True)
        raise typer.Exit(code=2) from e
    if json_output:
        typer.echo(result.model_dump_json(indent=2))
    else:
        render_result(result, Console())
    if result.status in ("blocked", "failed"):
        raise typer.Exit(code=1)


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
