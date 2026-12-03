"""Regression: the shared HTTP client must survive several asyncio.run calls (no respx)."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from pydantic import SecretStr

from es_nl2dsl.config import Settings
from es_nl2dsl.llm.models import ModelConfig
from es_nl2dsl.llm.openai_compat import aclose_clients, get_llm_client

_BODY = json.dumps(
    {
        "provider": "X",
        "model": "m",
        "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
).encode()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive, so pooled connections get reused

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(_BODY)))
        self.end_headers()
        self.wfile.write(_BODY)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def server_url() -> Iterator[str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_multiple_asyncio_run_calls_share_no_dead_loop_state(
    server_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    settings = Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="a",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
        openrouter_api_key=SecretStr("k"),
        openrouter_base_url=server_url,
    )
    model = ModelConfig(id="m", model="m", provider_order=["X"])

    async def one_run() -> list[str | None]:
        client = get_llm_client(model, settings)
        out: list[str | None] = []
        for _ in range(3):  # several calls per loop so keep-alive connections are reused
            r = await client.complete_json([{"role": "user", "content": "q"}], {}, model)
            out.append(r.provider)
        return out

    for _ in range(3):
        assert asyncio.run(one_run()) == ["X", "X", "X"]

    async def close() -> None:
        await aclose_clients()

    asyncio.run(close())
