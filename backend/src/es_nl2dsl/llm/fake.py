"""Offline LLM client for tests and demos."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from es_nl2dsl.llm.base import LLMResponse
from es_nl2dsl.llm.models import ModelConfig

logger = logging.getLogger(__name__)

NO_ANSWER_REASON = "Fake model: no recorded answer for this question."


def _abstain_json() -> str:
    return json.dumps(
        {
            "reasoning": "No recorded answer.",
            "abstain": True,
            "abstain_reason": NO_ANSWER_REASON,
            "time_range": None,
            "where": {"filter": [], "should": [], "must_not": [], "minimum_should_match": None},
            "size": None,
            "sort": [],
            "fields": None,
        }
    )


class FakeLLMClient:
    """Returns scripted output: ``responses`` is a callable on the messages, or a list that
    is consumed in order (the last item repeats once exhausted)."""

    def __init__(self, responses: Callable[[list[dict[str, str]]], str] | list[str]) -> None:
        self._responses = responses
        self._i = 0

    async def complete_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any], model: ModelConfig
    ) -> LLMResponse:
        if callable(self._responses):
            content = self._responses(messages)
        else:
            content = self._responses[min(self._i, len(self._responses) - 1)]
            self._i += 1
        return LLMResponse(
            content=content,
            model=model.model,
            provider="fake",
            usage=None,  # no tokens are counted, so none are reported
            cost_usd=None,
            latency_ms=0.0,
            finish_reason="stop",
        )


def recorded_client(path: Path) -> FakeLLMClient:
    """Fake client keyed on the content of the last ``user`` message."""
    try:
        table = {
            k: json.dumps(v) for k, v in cast(dict[str, Any], json.loads(path.read_text())).items()
        }
    except (OSError, ValueError):
        logger.warning("fake responses unreadable at %s; every question will abstain", path)
        table = {}

    def lookup(messages: list[dict[str, str]]) -> str:
        question = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        return table.get(question, _abstain_json())

    return FakeLLMClient(lookup)
