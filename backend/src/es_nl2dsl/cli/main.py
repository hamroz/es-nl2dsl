from __future__ import annotations

import asyncio

import typer

from es_nl2dsl import __version__
from es_nl2dsl.config import get_settings
from es_nl2dsl.es.client import make_client
from es_nl2dsl.es.setup import ensure_setup
from es_nl2dsl.indices import list_index_configs
from es_nl2dsl.logging import setup_logging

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


@app.command()
def setup() -> None:
    """Create or update the read-only Elasticsearch role and user."""
    setup_logging()
    for line in asyncio.run(_setup()):
        typer.echo(line)
