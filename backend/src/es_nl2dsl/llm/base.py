"""Transport-independent LLM types shared by every client."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel

if TYPE_CHECKING:
    from es_nl2dsl.llm.models import ModelConfig


class Usage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int | None = None


class LLMResponse(BaseModel):
    content: str
    model: str
    provider: str | None
    usage: Usage | None  # None when the client has no token counts (the fake model)
    cost_usd: float | None
    latency_ms: float
    finish_reason: str | None


class LLMError(Exception):
    """A failed model call. ``status`` is the HTTP status, or None for transport errors."""

    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.retryable = retryable


class LLMClient(Protocol):
    async def complete_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any], model: ModelConfig
    ) -> LLMResponse: ...
