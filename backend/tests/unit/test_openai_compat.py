from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from es_nl2dsl.config import Settings
from es_nl2dsl.llm.base import LLMError
from es_nl2dsl.llm.models import ModelConfig
from es_nl2dsl.llm.openai_compat import OpenAICompatClient, get_llm_client, main

BASE = "https://openrouter.ai/api/v1"
URL = f"{BASE}/chat/completions"
KEY = "sk-or-SUPERSECRET-123"
MODEL = ModelConfig(
    id="deepseek",
    model="deepseek/x",
    provider_order=["X"],
    quantizations=["fp8"],
)
SCHEMA: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
MSGS = [{"role": "user", "content": "hi"}]
OK: dict[str, Any] = {
    "id": "gen-1",
    "provider": "X",
    "model": "deepseek/x",
    "choices": [{"message": {"role": "assistant", "content": '{"a":1}'}, "finish_reason": "stop"}],
    "usage": {
        "prompt_tokens": 11,
        "completion_tokens": 7,
        "completion_tokens_details": {"reasoning_tokens": 3},
        "cost": 0.00042,
    },
}


class Sleeps:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, s: float) -> None:
        self.calls.append(s)


def _client(
    sleeps: Sleeps | None = None, http: httpx.AsyncClient | None = None
) -> OpenAICompatClient:
    return OpenAICompatClient(
        BASE, SecretStr(KEY), timeout_s=5.0, http=http, sleep=sleeps or Sleeps()
    )


@respx.mock
async def test_request_body_has_strict_schema_and_pinned_provider() -> None:
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    await _client().complete_json(MSGS, SCHEMA, MODEL)
    req = route.calls.last.request
    body = json.loads(req.content)
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "es_query", "strict": True, "schema": SCHEMA},
    }
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["provider"] == {
        "order": ["X"],
        "allow_fallbacks": False,
        "require_parameters": True,
        "data_collection": "deny",
        "quantizations": ["fp8"],
    }
    assert body["temperature"] == 0 and body["seed"] == 7
    assert body["model"] == "deepseek/x" and body["messages"] == MSGS
    assert body["max_tokens"] == 2048 and body["usage"] == {"include": True}
    assert "reasoning" not in body
    assert req.headers["authorization"] == f"Bearer {KEY}"


@respx.mock
async def test_optional_fields_omitted_or_added() -> None:
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    m = MODEL.model_copy(update={"quantizations": None, "seed": None, "reasoning_effort": "low"})
    await _client().complete_json(MSGS, SCHEMA, m)
    body = json.loads(route.calls.last.request.content)
    assert "quantizations" not in body["provider"] and "seed" not in body
    assert body["reasoning"] == {"effort": "low"}


@respx.mock
async def test_parses_content_provider_usage_cost() -> None:
    respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    r = await _client().complete_json(MSGS, SCHEMA, MODEL)
    assert r.content == '{"a":1}' and r.provider == "X" and r.model == "deepseek/x"
    assert r.usage is not None
    assert (r.usage.prompt_tokens, r.usage.completion_tokens, r.usage.reasoning_tokens) == (
        11,
        7,
        3,
    )
    assert r.cost_usd == 0.00042 and r.finish_reason == "stop" and r.latency_ms >= 0


@respx.mock
async def test_null_content_on_length_maps_to_empty_string() -> None:
    body = json.loads(json.dumps(OK))
    body["choices"][0] = {
        "message": {"role": "assistant", "content": None},
        "finish_reason": "length",
    }
    del body["usage"]["completion_tokens_details"]
    respx.post(URL).mock(return_value=httpx.Response(200, json=body))
    r = await _client().complete_json(MSGS, SCHEMA, MODEL)
    assert r.content == "" and r.finish_reason == "length"
    assert r.usage is not None and r.usage.reasoning_tokens is None


@respx.mock
async def test_200_with_error_body_raises() -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(200, json={"error": {"code": 502, "message": "upstream died"}})
    )
    sleeps = Sleeps()
    with pytest.raises(LLMError) as ei:
        await _client(sleeps).complete_json(MSGS, SCHEMA, MODEL)
    assert "upstream died" in ei.value.message and ei.value.retryable is True
    assert ei.value.status == 502
    assert sleeps.calls == [1.0, 2.0]


@respx.mock
async def test_200_error_non_retryable_code() -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(200, json={"error": {"code": 400, "message": "bad"}})
    )
    with pytest.raises(LLMError) as ei:
        await _client().complete_json(MSGS, SCHEMA, MODEL)
    assert ei.value.retryable is False and ei.value.status == 400


@respx.mock
async def test_malformed_200_raises() -> None:
    respx.post(URL).mock(return_value=httpx.Response(200, text="<html>nope</html>"))
    with pytest.raises(LLMError):
        await _client().complete_json(MSGS, SCHEMA, MODEL)
    respx.post(URL).mock(return_value=httpx.Response(200, json={"choices": []}))
    with pytest.raises(LLMError):
        await _client().complete_json(MSGS, SCHEMA, MODEL)


NO_ENDPOINT = "No endpoints found that support the provided parameters"


@pytest.mark.parametrize(
    ("response", "status", "retryable", "calls", "needle"),
    [
        (httpx.Response(429, json={"error": {"message": "slow down"}}), 429, True, 3, "slow down"),
        (httpx.Response(404, json={"error": {"message": NO_ENDPOINT}}), 404, False, 1, NO_ENDPOINT),
        (httpx.Response(500, text="boom"), 500, True, 3, "boom"),
        (httpx.ReadTimeout("t"), None, True, 3, ""),
    ],
)
@respx.mock
async def test_http_errors_raise_llm_error(
    response: httpx.Response | Exception,
    status: int | None,
    retryable: bool,
    calls: int,
    needle: str,
) -> None:
    if isinstance(response, httpx.Response):
        route = respx.post(URL).mock(return_value=response)
    else:
        route = respx.post(URL).mock(side_effect=response)
    sleeps = Sleeps()
    with pytest.raises(LLMError) as ei:
        await _client(sleeps).complete_json(MSGS, SCHEMA, MODEL)
    assert ei.value.status == status and ei.value.retryable is retryable
    assert needle in ei.value.message
    assert route.call_count == calls
    assert sleeps.calls == ([1.0, 2.0] if calls == 3 else [])


@respx.mock
async def test_retry_then_success() -> None:
    respx.post(URL).mock(side_effect=[httpx.Response(503, text="x"), httpx.Response(200, json=OK)])
    sleeps = Sleeps()
    r = await _client(sleeps).complete_json(MSGS, SCHEMA, MODEL)
    assert r.content == '{"a":1}' and sleeps.calls == [1.0]


@respx.mock
async def test_api_key_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    await _client().complete_json(MSGS, SCHEMA, MODEL)
    respx.post(URL).mock(return_value=httpx.Response(500, text="x"))
    with pytest.raises(LLMError):
        await _client().complete_json(MSGS, SCHEMA, MODEL)
    assert caplog.records
    text = caplog.text + "".join(str(r.args) for r in caplog.records)
    assert KEY not in text and "SUPERSECRET" not in text and "Bearer" not in text
    assert "deepseek/x" in caplog.text


def _settings(key: str | None) -> Settings:
    return Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="a",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
        openrouter_api_key=SecretStr(key) if key else None,
    )


async def test_get_llm_client_reuses_shared_http_per_base_url() -> None:
    s = _settings(KEY)
    a = get_llm_client(MODEL, s)
    b = get_llm_client(MODEL, s)
    assert isinstance(a, OpenAICompatClient) and isinstance(b, OpenAICompatClient)
    assert a.http is b.http


def test_get_llm_client_without_key_raises() -> None:
    with pytest.raises(LLMError) as ei:
        get_llm_client(MODEL, _settings(None))
    assert "OPENROUTER_API_KEY is not set" in ei.value.message


def test_get_llm_client_with_empty_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    # `.env.example` ships `OPENROUTER_API_KEY=`, which loads as an empty secret, not None
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    s = Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="a",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
    )
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY is not set"):
        get_llm_client(MODEL, s)


def test_empty_key_is_normalised_to_none() -> None:
    assert _settings(None).openrouter_api_key is None
    s = Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="a",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
        openrouter_api_key=SecretStr("  "),
    )
    assert s.openrouter_api_key is None


def test_smoke_with_empty_key_exits_nonzero_cleanly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    s = Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="a",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
    )
    code = main(["--smoke"], settings=s)
    err = capsys.readouterr().err
    assert code != 0 and "OPENROUTER_API_KEY is not set" in err and "Traceback" not in err


def test_smoke_without_key_exits_nonzero_cleanly(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--smoke"], settings=_settings(None))
    err = capsys.readouterr().err
    assert code != 0
    assert "OPENROUTER_API_KEY is not set" in err
    assert "Traceback" not in err


@respx.mock
def test_smoke_with_key_prints_provider_and_cost(capsys: pytest.CaptureFixture[str]) -> None:
    ok = json.loads(json.dumps(OK))
    ok["provider"] = "DeepInfra"
    ok["choices"][0]["message"]["content"] = '{"answer":"pong"}'
    respx.post(URL).mock(return_value=httpx.Response(200, json=ok))
    code = main(["--smoke"], settings=_settings(KEY))
    out = capsys.readouterr().out
    assert code == 0 and "DeepInfra" in out and "0.00042" in out and KEY not in out


@pytest.mark.parametrize(
    "patch",
    [
        {"provider": 123},
        {"choices": [{"message": {"content": ["a", "b"]}, "finish_reason": "stop"}]},
        {"usage": {"prompt_tokens": "lots", "completion_tokens": 1}},
        {"usage": {"prompt_tokens": 1, "completion_tokens": [1]}},
    ],
)
@respx.mock
async def test_malformed_shapes_in_200_become_llm_error(patch: dict[str, Any]) -> None:
    respx.post(URL).mock(return_value=httpx.Response(200, json={**OK, **patch}))
    with pytest.raises(LLMError) as exc:
        await _client().complete_json(MSGS, SCHEMA, MODEL)
    assert exc.value.status == 200 and exc.value.retryable is False
    assert len(respx.calls) == 1  # not retried
