from __future__ import annotations

from fastapi import FastAPI

from es_nl2dsl import __version__


def create_app() -> FastAPI:
    app = FastAPI(title="es-nl2dsl", version=__version__)

    @app.get("/health")
    def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok", "version": __version__}

    return app
