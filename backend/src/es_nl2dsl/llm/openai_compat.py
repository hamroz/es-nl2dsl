"""OpenAI-compatible chat-completions client for OpenRouter (plain httpx).

Sends a strict ``json_schema`` response format with a pinned provider and no fallbacks.
Run ``python -m es_nl2dsl.llm.openai_compat --smoke`` for a manual live check.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, cast

import httpx
import typer
from pydantic import SecretStr, ValidationError

from es_nl2dsl.config import Settings, get_settings
from es_nl2dsl.llm.base import LLMClient, LLMError, LLMResponse, Usage
from es_nl2dsl.llm.fake import recorded_client
from es_nl2dsl.llm.models import ModelConfig, load_models
from es_nl2dsl.logging import setup_logging

logger = logging.getLogger(__name__)

_RETRIES = 2  # 3 calls in total
_BACKOFF_S = 1.0  # 1 s, then 2 s


def _is_retryable_status(status: int) -> bool:
    return status == 429 or status >= 500


def _error_message(body: Any, fallback: str) -> str:
    if isinstance(body, dict):
        err = cast(dict[str, Any], body).get("error")
        if isinstance(err, dict):
            msg = cast(dict[str, Any], err).get("message")
            if isinstance(msg, str) and msg:
                return msg
        elif isinstance(err, str) and err:
            return err
    return fallback


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str,
        api_key: SecretStr,
        timeout_s: float,
        http: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._api_key = api_key
        self._timeout_s = timeout_s
        self.http = http if http is not None else httpx.AsyncClient()
        self._sleep = sleep

    def _body(
        self, messages: list[dict[str, str]], schema: dict[str, Any], model: ModelConfig
    ) -> dict[str, Any]:
        provider: dict[str, Any] = {
            "order": model.provider_order,
            "allow_fallbacks": False,
            "require_parameters": True,
            "data_collection": "deny",
        }
        if model.quantizations:
            provider["quantizations"] = model.quantizations
        body: dict[str, Any] = {
            "model": model.model,
            "messages": messages,
            "temperature": model.temperature,
            "max_tokens": model.max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "es_query", "strict": True, "schema": schema},
            },
            "provider": provider,
            "usage": {"include": True},
        }
        if model.seed is not None:
            body["seed"] = model.seed
        if model.reasoning_effort is not None:
            body["reasoning"] = {"effort": model.reasoning_effort}
        return body

    async def _once(self, body: dict[str, Any], model: ModelConfig) -> LLMResponse:
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        started = time.perf_counter()
        try:
            resp = await self.http.post(
                self._url, json=body, headers=headers, timeout=self._timeout_s
            )
        except httpx.TimeoutException as e:
            raise LLMError(f"timeout calling {model.model}: {e!r}", retryable=True) from e
        except httpx.TransportError as e:
            raise LLMError(f"transport error calling {model.model}: {e!r}", retryable=True) from e
        latency_ms = (time.perf_counter() - started) * 1000

        try:
            data: Any = resp.json()
        except ValueError:
            data = None
        if resp.status_code != 200:
            msg = _error_message(data, resp.text[:300] or f"HTTP {resp.status_code}")
            raise LLMError(
                msg, status=resp.status_code, retryable=_is_retryable_status(resp.status_code)
            )
        if not isinstance(data, dict):
            raise LLMError("response body is not a JSON object", status=200)
        d = cast(dict[str, Any], data)
        if d.get("error") is not None:
            err: Any = d["error"]
            code = cast(dict[str, Any], err).get("code") if isinstance(err, dict) else None
            status = code if isinstance(code, int) else 200
            raise LLMError(
                _error_message(d, "error object in 200 response"),
                status=status,
                retryable=_is_retryable_status(status),
            )
        choices = d.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMError("response has no choices", status=200)
        try:
            return self._parse_choice(d, cast(list[Any], choices)[0], model, latency_ms)
        except (ValueError, TypeError, AttributeError) as e:  # incl. pydantic ValidationError
            raise LLMError(
                f"malformed response from {model.model}: {type(e).__name__}: {str(e)[:200]}",
                status=200,
                retryable=False,
            ) from e

    @staticmethod
    def _parse_choice(
        d: dict[str, Any], first: Any, model: ModelConfig, latency_ms: float
    ) -> LLMResponse:
        choice = cast(dict[str, Any], first)
        message = cast(dict[str, Any], choice.get("message") or {})
        raw_usage = cast(dict[str, Any], d.get("usage") or {})
        details = cast(dict[str, Any], raw_usage.get("completion_tokens_details") or {})
        usage = Usage(
            prompt_tokens=int(raw_usage.get("prompt_tokens") or 0),
            completion_tokens=int(raw_usage.get("completion_tokens") or 0),
            reasoning_tokens=details.get("reasoning_tokens"),
        )
        cost = raw_usage.get("cost")
        return LLMResponse(
            content=message.get("content") or "",
            model=str(d.get("model") or model.model),
            provider=d.get("provider"),
            usage=usage,
            cost_usd=float(cost) if cost is not None else None,
            latency_ms=latency_ms,
            finish_reason=choice.get("finish_reason"),
        )

    async def complete_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any], model: ModelConfig
    ) -> LLMResponse:
        body = self._body(messages, schema, model)
        for attempt in range(_RETRIES + 1):
            try:
                result = await self._once(body, model)
            except LLMError as e:
                logger.warning(
                    "llm call failed model=%s attempt=%d status=%s retryable=%s: %s",
                    model.model,
                    attempt + 1,
                    e.status,
                    e.retryable,
                    e.message,
                )
                if not e.retryable or attempt == _RETRIES:
                    raise
                await self._sleep(_BACKOFF_S * 2**attempt)
                continue
            usage = result.usage
            logger.info(
                "llm call model=%s provider=%s latency_ms=%.0f prompt_tokens=%s "
                "completion_tokens=%s reasoning_tokens=%s cost_usd=%s finish=%s",
                result.model,
                result.provider,
                result.latency_ms,
                usage.prompt_tokens if usage else None,
                usage.completion_tokens if usage else None,
                usage.reasoning_tokens if usage else None,
                result.cost_usd,
                result.finish_reason,
            )
            return result
        raise AssertionError("unreachable")  # pragma: no cover


# Lifecycle: one shared httpx.AsyncClient per (base_url, running event loop), created lazily.
# A pooled connection is bound to the loop that opened it, so a client must never outlive
# its loop: entries whose loop has closed are dropped (not awaited; their loop is gone) on
# the next lookup. Timeouts are per request. Without a running loop, an unshared client is
# returned. ``aclose_clients()`` closes the current loop's clients (call it in a finally).
_HTTP_CLIENTS: dict[tuple[str, int], tuple[asyncio.AbstractEventLoop, httpx.AsyncClient]] = {}


def _shared_http(base_url: str) -> httpx.AsyncClient:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return httpx.AsyncClient()
    for key, (owner, _) in list(_HTTP_CLIENTS.items()):
        if owner.is_closed():
            del _HTTP_CLIENTS[key]
    key = (base_url, id(loop))
    entry = _HTTP_CLIENTS.get(key)
    if entry is None or entry[1].is_closed:
        entry = (loop, httpx.AsyncClient())
        _HTTP_CLIENTS[key] = entry
    return entry[1]


async def aclose_clients() -> None:
    loop = asyncio.get_running_loop()
    for key, (owner, client) in list(_HTTP_CLIENTS.items()):
        if owner is loop:
            del _HTTP_CLIENTS[key]
            await client.aclose()


def get_llm_client(
    model: ModelConfig, settings: Settings, http: httpx.AsyncClient | None = None
) -> LLMClient:
    if model.backend == "fake":
        return recorded_client(settings.config_dir / "fake_responses.json")
    if settings.openrouter_api_key is None or not settings.openrouter_api_key.get_secret_value():
        raise LLMError("OPENROUTER_API_KEY is not set")
    return OpenAICompatClient(
        settings.openrouter_base_url,
        settings.openrouter_api_key,
        settings.llm_timeout_s,
        http=http if http is not None else _shared_http(settings.openrouter_base_url),
    )


_SMOKE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}


async def _smoke(model: ModelConfig, settings: Settings) -> int:
    client = get_llm_client(model, settings)
    messages = [{"role": "user", "content": 'Reply with JSON {"answer": "pong"}.'}]
    try:
        resp = await client.complete_json(messages, _SMOKE_SCHEMA, model)
    except LLMError as e:
        typer.echo(f"LLM call failed (status={e.status}): {e.message}", err=True)
        return 1
    finally:
        await aclose_clients()
    typer.echo(f"model={resp.model} provider={resp.provider} cost_usd={resp.cost_usd}")
    typer.echo(f"finish_reason={resp.finish_reason} content={resp.content}")
    try:
        json.loads(resp.content)
    except ValueError:
        typer.echo("content is not valid JSON", err=True)
        return 1
    if resp.provider not in model.provider_order:
        typer.echo(f"provider {resp.provider!r} is not the pinned {model.provider_order}", err=True)
        return 1
    return 0


def main(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m es_nl2dsl.llm.openai_compat")
    parser.add_argument("--smoke", action="store_true", help="live call with a tiny strict schema")
    args = parser.parse_args(argv)
    if not args.smoke:
        parser.print_help()
        return 2
    setup_logging("WARNING")
    try:
        cfg = settings if settings is not None else get_settings()
    except ValidationError as e:
        if not os.environ.get("OPENROUTER_API_KEY"):
            typer.echo("OPENROUTER_API_KEY is not set", err=True)
            return 2
        typer.echo(f"Settings are invalid (check .env): {e.error_count()} error(s)", err=True)
        return 2
    if cfg.openrouter_api_key is None:
        typer.echo("OPENROUTER_API_KEY is not set", err=True)
        return 2
    model = next((m for m in load_models(cfg) if m.backend == "openai_compat"), None)
    if model is None:
        typer.echo("no openai_compat model configured in models.yaml", err=True)
        return 2
    return asyncio.run(_smoke(model, cfg))


if __name__ == "__main__":
    raise SystemExit(main())
