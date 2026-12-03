from __future__ import annotations

import json
from typing import Any, cast

import pytest
from _gen_support import empty_where, ir_json, profile, settings
from elastic_transport import ApiResponseMeta, HttpHeaders, NodeConfig
from elasticsearch import (
    AsyncElasticsearch,
    BadRequestError,
    ConnectionError,
    ConnectionTimeout,
    TransportError,
)

from es_nl2dsl.config import Settings
from es_nl2dsl.es.executor import ExecutionResult
from es_nl2dsl.generation.pipeline import (
    GenerationResult,
    Pipeline,
    UnknownIndexError,
    UnknownModelError,
)
from es_nl2dsl.guardrails.policy import Check
from es_nl2dsl.indices import IndexConfig, PolicyConfig
from es_nl2dsl.llm.base import LLMClient, LLMError, LLMResponse
from es_nl2dsl.llm.fake import FakeLLMClient
from es_nl2dsl.llm.models import ModelConfig
from es_nl2dsl.schema.profile import IndexProfile

QUESTION = "Show bot traffic on Friday morning"


class StubCache:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    async def get(self, cfg: IndexConfig) -> IndexProfile:
        self.calls += 1
        if self.error:
            raise self.error
        return profile()


class StubExecutor:
    def __init__(self, result: ExecutionResult | Exception | None = None) -> None:
        self.result = result or ExecutionResult(
            total=2,
            hits=[{"_id": "a", "_source": {"attack_type": "Bot"}}],
            took_ms=3,
            checks=[Check(name="hit_count_cap", passed=True, detail="Matches 2 documents.")],
            blocked=False,
        )
        self.calls: list[dict[str, Any]] = []

    async def __call__(
        self, es: AsyncElasticsearch, index: str, es_query: dict[str, Any], policy: PolicyConfig
    ) -> ExecutionResult:
        self.calls.append({"index": index, "es_query": es_query, "policy": policy})
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class RaisingLLM:
    async def complete_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any], model: ModelConfig
    ) -> LLMResponse:
        raise LLMError("429 slow down", status=429, retryable=True)


def make_pipeline(
    outputs: list[str] | LLMClient,
    executor: StubExecutor | None = None,
    cache: StubCache | None = None,
    s: Settings | None = None,
) -> tuple[Pipeline, StubExecutor, list[tuple[ModelConfig, Settings]]]:
    client = FakeLLMClient(outputs) if isinstance(outputs, list) else outputs
    seen: list[tuple[ModelConfig, Settings]] = []

    def factory(model: ModelConfig, st: Settings) -> LLMClient:
        seen.append((model, st))
        return client

    ex = executor or StubExecutor()
    pipeline = Pipeline(
        cast(AsyncElasticsearch, object()),
        cache or StubCache(),  # pyright: ignore[reportArgumentType]
        s or settings(),
        llm_factory=factory,
        executor=ex,
    )
    return pipeline, ex, seen


async def test_ok_path_compiles_and_executes() -> None:
    pipeline, ex, seen = make_pipeline([ir_json()])
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert r.status == "ok" and r.stage is None and r.error is None
    assert (r.question, r.index, r.model_id) == (QUESTION, "cic-ids2017", "deepseek")
    assert r.ir is not None and r.es_query is not None
    assert r.es_query["size"] == 20
    assert {"term": {"attack_type": "Bot"}} in r.es_query["query"]["bool"]["filter"]
    assert r.default_window_applied is False
    assert [c.name for c in r.checks][-1] == "hit_count_cap"
    assert r.checks[0].name == "fields_known"
    assert all(c.passed for c in r.checks)
    assert r.execution is not None and r.execution.total == 2
    assert r.llm is not None and r.llm.provider == "fake" and r.raw_output == ir_json()
    assert len(ex.calls) == 1 and ex.calls[0]["index"] == "cic-ids2017"
    assert ex.calls[0]["es_query"] == r.es_query
    t = r.timings
    assert t.total_ms >= t.llm_ms >= 0 and t.validate_ms >= 0 and t.execute_ms >= 0
    assert seen[0][0].id == "deepseek"
    # serialisable for --json and the API
    assert GenerationResult.model_validate_json(r.model_dump_json()) == r


async def test_size_parameter_and_model_size() -> None:
    pipeline, _, _ = make_pipeline([ir_json()])
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek", size=7)
    assert r.es_query is not None and r.es_query["size"] == 7
    pipeline, _, _ = make_pipeline([ir_json(size=50)])
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek", size=7)
    assert r.es_query is not None and r.es_query["size"] == 50  # the model's explicit size wins


async def test_model_size_over_cap_is_blocked() -> None:
    pipeline, ex, _ = make_pipeline([ir_json(size=5000)])
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("blocked", "policy")
    assert any(c.name == "size_cap" and not c.passed for c in r.checks)
    assert ex.calls == []


async def test_execute_false_skips_executor() -> None:
    pipeline, ex, _ = make_pipeline([ir_json()])
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek", execute=False)
    assert r.status == "ok" and r.es_query is not None and r.execution is None
    assert ex.calls == []


BASE_WHERE = empty_where(filter=[{"kind": "term", "field": "attack_type", "value": "Bot"}])
RANGE_NO_BOUNDS = {
    "kind": "range",
    "field": "bytes_out",
    "gte": None,
    "gt": None,
    "lte": None,
    "lt": None,
}


@pytest.mark.parametrize(
    "output",
    [
        pytest.param("not json", id="not-json"),
        pytest.param('{"reasoning": "x", "abst', id="truncated"),
        pytest.param('{"answer": 42}', id="wrong-shape"),
        pytest.param("[]", id="json-array"),
        pytest.param(ir_json(where=empty_where(filter=[RANGE_NO_BOUNDS])), id="range-no-bounds"),
        pytest.param(
            ir_json(
                where=empty_where(filter=[{"kind": "terms", "field": "dst_port", "values": []}])
            ),
            id="terms-empty",
        ),
        pytest.param(ir_json(reasoning="x" * 2001), id="reasoning-too-long"),
        pytest.param(ir_json(size=-1), id="negative-size"),
        pytest.param(
            ir_json(time_range={"gte": "2017-07-07T09:00:00", "lte": "2017-07-07T15:00:00Z"}),
            id="time-without-timezone",
        ),
    ],
)
async def test_unparseable_output_is_parse_failure(output: str) -> None:
    pipeline, ex, _ = make_pipeline([output])
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("failed", "parse")
    assert r.raw_output == output
    assert r.error
    assert r.ir is None and r.es_query is None and r.execution is None
    assert r.llm is not None
    assert ex.calls == []


async def test_truncated_by_max_tokens_is_parse_failure_mentioning_length() -> None:
    class Truncating:
        async def complete_json(
            self, messages: list[dict[str, str]], schema: dict[str, Any], model: ModelConfig
        ) -> LLMResponse:
            resp = await FakeLLMClient([""]).complete_json(messages, schema, model)
            return resp.model_copy(update={"finish_reason": "length"})

    pipeline, _, _ = make_pipeline(Truncating())
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("failed", "parse")
    assert r.raw_output == ""
    assert r.error is not None and "finish_reason=length" in r.error


async def test_abstain_passthrough() -> None:
    out = ir_json(
        abstain=True, abstain_reason="not about flows", time_range=None, where=empty_where()
    )
    pipeline, ex, _ = make_pipeline([out])
    r = await pipeline.run("weather?", "cic-ids2017", "deepseek")
    assert r.status == "abstained" and r.stage is None
    assert r.ir is not None and r.ir.abstain_reason == "not about flows"
    assert r.es_query is None and r.execution is None and r.checks == []
    assert ex.calls == []


async def test_policy_failure_blocks_without_executing() -> None:
    out = ir_json(
        where=empty_where(filter=[{"kind": "term", "field": "attack_type", "value": "Port Scan"}])
    )
    pipeline, ex, _ = make_pipeline([out])
    r = await pipeline.run("Show port scan flows", "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("blocked", "policy")
    failed = [c for c in r.checks if not c.passed]
    assert [c.name for c in failed] == ["known_values"]
    assert "PortScan" in failed[0].detail
    assert r.ir is not None and r.es_query is None and r.execution is None
    assert ex.calls == []


async def test_executor_block_is_blocked_at_execute() -> None:
    blocked = ExecutionResult(
        total=50000,
        hits=[],
        took_ms=0,
        checks=[Check(name="hit_count_cap", passed=False, detail="Matches 50,000 documents.")],
        blocked=True,
    )
    pipeline, _, _ = make_pipeline([ir_json()], executor=StubExecutor(blocked))
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("blocked", "execute")
    assert r.es_query is not None and r.execution is not None and r.execution.blocked
    assert [c.name for c in r.checks][-1] == "hit_count_cap" and not r.checks[-1].passed
    assert len(r.checks) == 9  # 8 policy checks + executor check


def _bad_request() -> BadRequestError:
    meta = ApiResponseMeta(
        status=400,
        http_version="1.1",
        headers=HttpHeaders(),
        duration=0.0,
        node=NodeConfig("http", "localhost", 9200),
    )
    return BadRequestError("search_phase_execution_exception", meta, {"error": "bad"})


@pytest.mark.parametrize(
    "error",
    [
        ConnectionError("refused"),
        ConnectionTimeout("timed out"),
        TransportError("boom"),
        _bad_request(),
    ],
)
async def test_elasticsearch_errors_are_failed_execute(error: Exception) -> None:
    pipeline, _, _ = make_pipeline([ir_json()], executor=StubExecutor(error))
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("failed", "execute")
    assert r.error and type(error).__name__ in r.error
    assert r.es_query is not None and r.execution is None
    assert len(r.checks) == 8  # the policy checks are kept


async def test_llm_error_is_failure_not_exception() -> None:
    pipeline, ex, _ = make_pipeline(RaisingLLM())
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("failed", "llm")
    assert r.error == "429 slow down"
    assert r.raw_output is None and r.llm is None
    assert ex.calls == []


async def test_llm_factory_error_is_llm_failure() -> None:
    def factory(model: ModelConfig, st: Settings) -> LLMClient:
        raise LLMError("OPENROUTER_API_KEY is not set")

    pipeline = Pipeline(
        cast(AsyncElasticsearch, object()),
        StubCache(),  # pyright: ignore[reportArgumentType]
        settings(),
        llm_factory=factory,
        executor=StubExecutor(),
    )
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("failed", "llm")
    assert r.error == "OPENROUTER_API_KEY is not set"


async def test_profile_failure_is_failed_without_stage() -> None:
    pipeline, _, _ = make_pipeline([ir_json()], cache=StubCache(ConnectionError("refused")))
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert r.status == "failed" and r.stage is None
    assert r.error and "ConnectionError" in r.error


@pytest.mark.parametrize(
    ("time_range", "applied"),
    [
        (None, True),
        ({"gte": "2017-07-07T09:00:00Z", "lte": None}, True),
        ({"gte": "2017-07-07T09:00:00Z", "lte": "2017-07-07T10:00:00Z"}, False),
    ],
)
async def test_default_window_flag_set(time_range: dict[str, Any] | None, applied: bool) -> None:
    pipeline, _, _ = make_pipeline([ir_json(time_range=time_range)])
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert r.status == "ok"
    assert r.default_window_applied is applied
    assert r.ir is not None and r.ir.time_range is not None
    assert r.ir.time_range.gte is not None and r.ir.time_range.lte is not None
    assert next(c for c in r.checks if c.name == "time_window_present").passed


@pytest.mark.parametrize(
    ("index", "model", "message"),
    [("nope", "deepseek", "unknown index: nope"), ("cic-ids2017", "nope", "unknown model: nope")],
)
async def test_unknown_index_or_model_raises_key_error(
    index: str, model: str, message: str
) -> None:
    pipeline, ex, seen = make_pipeline([ir_json()])
    with pytest.raises(UnknownIndexError if "index" in message else UnknownModelError) as exc:
        await pipeline.run(QUESTION, index, model)
    assert exc.value.args[0] == message
    assert ex.calls == [] and seen == []


def test_dumped_json_is_plain() -> None:
    # guards the serialisation contract used by `ask --json` and the API
    assert (
        json.loads(
            GenerationResult(
                question="q", index="i", model_id="m", status="failed"
            ).model_dump_json()
        )["status"]
        == "failed"
    )


async def test_unexpected_exception_is_logged_and_returned_as_failed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    pipeline, _, _ = make_pipeline([ir_json()], executor=StubExecutor(RuntimeError("kaboom")))
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert r.status == "failed" and r.stage == "internal"
    assert r.error == "internal error: RuntimeError: kaboom"
    # what the run produced before the error is kept
    assert r.raw_output == ir_json() and r.llm is not None
    assert r.timings.total_ms > 0 and r.timings.total_ms >= r.timings.llm_ms
    assert any(rec.exc_info and "kaboom" in str(rec.exc_info[1]) for rec in caplog.records)


async def test_internal_error_before_the_model_call_has_no_model_fields() -> None:
    pipeline, _, _ = make_pipeline([ir_json()], cache=StubCache(RuntimeError("profile bug")))
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")
    assert (r.status, r.stage) == ("failed", "internal")
    assert r.llm is None and r.raw_output is None


async def test_stray_key_error_is_not_reported_as_unknown_index() -> None:
    pipeline, _, _ = make_pipeline([ir_json()], executor=StubExecutor(KeyError("oops")))
    r = await pipeline.run(QUESTION, "cic-ids2017", "deepseek")  # must not raise
    assert r.status == "failed" and r.error is not None and "KeyError" in r.error
