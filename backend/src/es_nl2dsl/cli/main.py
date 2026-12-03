from __future__ import annotations

import typer

from es_nl2dsl import __version__

app = typer.Typer(help="es-nl2dsl command line interface.", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)
