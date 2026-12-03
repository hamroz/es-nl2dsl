"""End-to-end generation: question -> prompt -> LLM -> IR -> policy -> ES query -> execute.

``Pipeline.run`` returns a ``GenerationResult`` for every outcome of the run itself (LLM
failure, unparseable output, abstention, policy block, execution failure) and does not
raise for them. Two exceptions, both raised *before* any work starts: an unknown index
name or an unknown model id raises ``KeyError`` (the API maps it to 404/422). Any other,
unexpected exception is logged and returned as ``failed`` with ``stage="internal"``, keeping
whatever the run had produced so far (timings, the model response and its raw text).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol

from elasticsearch import ApiError, AsyncElasticsearch, TransportError
from pydantic import BaseModel, ValidationError

from es_nl2dsl.config import Settings
from es_nl2dsl.dsl.compile import to_es
from es_nl2dsl.dsl.ir import GeneratedQuery
from es_nl2dsl.es.executor import ExecutionResult, execute
from es_nl2dsl.generation.prompt import build_messages
from es_nl2dsl.guardrails.policy import Check, apply_default_window, validate_query
from es_nl2dsl.indices import IndexConfig, PolicyConfig, load_index_config
from es_nl2dsl.llm.base import LLMClient, LLMError, LLMResponse
from es_nl2dsl.llm.models import ModelConfig, load_models
from es_nl2dsl.llm.openai_compat import get_llm_client
from es_nl2dsl.schema.output_schema import build_output_schema
from es_nl2dsl.schema.profile import IndexProfile

logger = logging.getLogger(__name__)

GenerationStatus = Literal["ok", "abstained", "blocked", "failed"]
Stage = Literal["llm", "parse", "policy", "execute", "internal"]

_ERROR_MAX = 300


class UnknownIndexError(KeyError):
    """No config for the requested index."""


class UnknownModelError(KeyError):
    """The requested model id is not in the registry."""


class Timings(BaseModel):
    llm_ms: float = 0.0
    validate_ms: float = 0.0
    execute_ms: float = 0.0
    total_ms: float = 0.0


class GenerationResult(BaseModel):
    """Outcome of one run. ``stage`` is set when ``status`` is ``failed`` or ``blocked``,
    except for a failure to build the schema/profile before the model is called, which
    is ``failed`` with ``stage=None``. ``stage="internal"`` marks an unexpected error (a bug),
    wherever it happened."""

    status: GenerationStatus
    stage: Stage | None = None
    question: str
    index: str
    model_id: str
    ir: GeneratedQuery | None = None  # as compiled: the default window is already applied
    es_query: dict[str, Any] | None = None
    default_window_applied: bool = False
    checks: list[Check] = []
    execution: ExecutionResult | None = None
    raw_output: str | None = None
    error: str | None = None
    llm: LLMResponse | None = None
    timings: Timings = Timings()


class _Progress:
    """What a run has produced so far, so an unexpected error can still report it."""

    def __init__(self) -> None:
        self.started = time.perf_counter()
        self.timings = Timings()
        self.llm: LLMResponse | None = None
        self.raw_output: str | None = None


class ProfileSource(Protocol):
    async def get(self, cfg: IndexConfig) -> IndexProfile: ...


type LLMFactory = Callable[[ModelConfig, Settings], LLMClient]
type Executor = Callable[
    [AsyncElasticsearch, str, dict[str, Any], PolicyConfig], Awaitable[ExecutionResult]
]


def _ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _ERROR_MAX else text[: _ERROR_MAX - 1] + "…"


def _exc_message(e: Exception) -> str:
    return _short(f"{type(e).__name__}: {e}")


def _parse_error(e: ValueError, resp: LLMResponse) -> str:
    if isinstance(e, ValidationError):
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "output"
        detail = f"{e.error_count()} validation error(s); first: {where}: {first['msg']}"
    else:
        detail = str(e)
    msg = f"model output could not be parsed: {detail}"
    if resp.finish_reason == "length":
        msg += " (output was cut off: finish_reason=length)"
    return _short(msg)


class Pipeline:
    def __init__(
        self,
        es_reader: AsyncElasticsearch,
        cache: ProfileSource,
        settings: Settings,
        llm_factory: LLMFactory = get_llm_client,
        executor: Executor = execute,
    ) -> None:
        self._es = es_reader
        self._cache = cache
        self._settings = settings
        self._llm_factory = llm_factory
        self._executor = executor

    @property
    def settings(self) -> Settings:
        return self._settings

    async def run(
        self,
        question: str,
        index: str,
        model_id: str,
        execute: bool = True,
        size: int = 20,
    ) -> GenerationResult:
        """Run the pipeline. Raises only ``UnknownIndexError`` / ``UnknownModelError``."""
        try:
            cfg = load_index_config(index, self._settings)
        except KeyError as e:
            raise UnknownIndexError(f"unknown index: {index}") from e
        model = next((m for m in load_models(self._settings) if m.id == model_id), None)
        if model is None:
            raise UnknownModelError(f"unknown model: {model_id}")
        progress = _Progress()
        try:
            return await self._run(question, index, model_id, cfg, model, execute, size, progress)
        except Exception as e:  # last resort: a run must never crash the caller or a benchmark
            logger.exception("unexpected error in generation pipeline")
            progress.timings.total_ms = _ms(progress.started)
            return GenerationResult(
                status="failed",
                stage="internal",
                question=question,
                index=index,
                model_id=model_id,
                error=_short(f"internal error: {type(e).__name__}: {e}"),
                raw_output=progress.raw_output,
                llm=progress.llm,
                timings=progress.timings,
            )

    async def _run(
        self,
        question: str,
        index: str,
        model_id: str,
        cfg: IndexConfig,
        model: ModelConfig,
        execute: bool,
        size: int,
        progress: _Progress,
    ) -> GenerationResult:
        started = progress.started
        timings = progress.timings

        def finish(status: GenerationStatus, **fields: Any) -> GenerationResult:
            timings.total_ms = _ms(started)
            result = GenerationResult(
                status=status,
                question=question,
                index=index,
                model_id=model_id,
                timings=timings,
                **fields,
            )
            logger.info(
                "generation index=%s model=%s status=%s stage=%s total_ms=%.0f",
                index,
                model_id,
                result.status,
                result.stage,
                timings.total_ms,
            )
            return result

        # 1. profile and schema
        try:
            profile = await self._cache.get(cfg)
            schema = build_output_schema(profile, cfg)
        except (ApiError, TransportError, ValueError) as e:
            return finish("failed", error=_exc_message(e))

        # 2. model call
        t = time.perf_counter()
        try:
            client = self._llm_factory(model, self._settings)
            resp = await client.complete_json(build_messages(question, profile, cfg), schema, model)
        except LLMError as e:
            timings.llm_ms = _ms(t)
            return finish("failed", stage="llm", error=_short(e.message))
        timings.llm_ms = _ms(t)
        raw = resp.content
        progress.llm, progress.raw_output = resp, raw

        # 3. parse
        try:
            ir = GeneratedQuery.model_validate_json(raw)
        except ValueError as e:  # includes pydantic ValidationError
            return finish(
                "failed", stage="parse", raw_output=raw, error=_parse_error(e, resp), llm=resp
            )

        # 4. abstain
        if ir.abstain:
            return finish("abstained", ir=ir, raw_output=raw, llm=resp)

        # 5-7. default window, policy, compile
        t = time.perf_counter()
        ir, window_applied = apply_default_window(ir, cfg)
        report = validate_query(ir, profile, cfg)
        checks = list(report.checks)
        common: dict[str, Any] = {
            "ir": ir,
            "default_window_applied": window_applied,
            "raw_output": raw,
            "llm": resp,
        }
        if not report.passed:
            timings.validate_ms = _ms(t)
            return finish("blocked", stage="policy", checks=checks, **common)
        es_query = to_es(ir, cfg, default_size=min(size, cfg.policy.max_size))
        timings.validate_ms = _ms(t)

        # 8. execute
        if not execute:
            return finish("ok", es_query=es_query, checks=checks, **common)
        t = time.perf_counter()
        try:
            result = await self._executor(self._es, index, es_query, cfg.policy)
        except (ApiError, TransportError) as e:
            timings.execute_ms = _ms(t)
            return finish(
                "failed",
                stage="execute",
                es_query=es_query,
                checks=checks,
                error=_exc_message(e),
                **common,
            )
        timings.execute_ms = _ms(t)
        checks += result.checks
        if result.blocked:
            return finish(
                "blocked",
                stage="execute",
                es_query=es_query,
                checks=checks,
                execution=result,
                **common,
            )
        return finish("ok", es_query=es_query, checks=checks, execution=result, **common)
