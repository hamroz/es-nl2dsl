"""Write the OpenAPI schema: ``python -m es_nl2dsl.api.export_openapi <path>``.

The output is deterministic (sorted keys, two-space indent, trailing newline) so CI can
diff it against the committed ``frontend/openapi.json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from es_nl2dsl.api.app import create_app
from es_nl2dsl.config import Settings


def render() -> str:
    # Placeholder credentials: building the schema never contacts Elasticsearch, and the
    # schema does not depend on settings, so no .env is needed (e.g. in CI).
    settings = Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="unused",  # pyright: ignore[reportArgumentType]
        es_reader_password="unused",  # pyright: ignore[reportArgumentType]
    )
    return json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write("usage: python -m es_nl2dsl.api.export_openapi <path>\n")
        return 2
    path = Path(argv[1])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
