"""Request and response models of the HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class ErrorDetail(BaseModel):
    detail: str


class IndexSummary(BaseModel):
    name: str
    description: str
    doc_count: int
    # Configured span [start, end): drives the default time window.
    data_span: tuple[datetime, datetime]
    # First and last document time actually loaded (both inclusive); None when empty.
    loaded_span: tuple[datetime, datetime] | None


class ModelSummary(BaseModel):
    id: str
    model: str
    provider_order: list[str]


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)
    ]
    index: str
    model_id: str
    size: Annotated[int, Field(ge=1, le=1000)] = 20
