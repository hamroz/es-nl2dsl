"""Typed query IR the LLM fills in. Strict-JSON-schema friendly: every key present,
optional values are ``None``. Compiled to Elasticsearch DSL by ``compile.to_es``."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TermFilter(_Strict):
    kind: Literal["term"]
    field: str
    value: str | int | float | bool


class TermsFilter(_Strict):
    kind: Literal["terms"]
    field: str
    values: list[str | int | float] = Field(min_length=1, max_length=100)


class RangeFilter(_Strict):
    kind: Literal["range"]
    field: str
    gte: float | str | None
    gt: float | str | None
    lte: float | str | None
    lt: float | str | None

    @model_validator(mode="after")
    def _needs_a_bound(self) -> RangeFilter:
        if self.gte is None and self.gt is None and self.lte is None and self.lt is None:
            raise ValueError("range filter needs at least one bound")
        return self


class ExistsFilter(_Strict):
    kind: Literal["exists"]
    field: str


Leaf = Annotated[
    TermFilter | TermsFilter | RangeFilter | ExistsFilter,
    Field(discriminator="kind"),
]


class BoolInner(_Strict):
    """Second (innermost) bool level: leaves only."""

    kind: Literal["bool"]
    filter: list[Leaf]
    should: list[Leaf]
    must_not: list[Leaf]
    minimum_should_match: int | None


OuterClause = Annotated[
    TermFilter | TermsFilter | RangeFilter | ExistsFilter | BoolInner,
    Field(discriminator="kind"),
]


class BoolOuter(_Strict):
    """Top-level bool: leaves or one nested BoolInner. Depth is capped at 2."""

    filter: list[OuterClause]
    should: list[OuterClause]
    must_not: list[OuterClause]
    minimum_should_match: int | None


class TimeRange(_Strict):
    gte: AwareDatetime | None
    lte: AwareDatetime | None


class SortSpec(_Strict):
    field: str
    order: Literal["asc", "desc"]


class GeneratedQuery(_Strict):
    reasoning: str = Field(max_length=2000)
    abstain: bool
    abstain_reason: str | None
    time_range: TimeRange | None
    where: BoolOuter
    size: Annotated[int, Field(ge=0)] | None  # bound checked here, not in the JSON Schema (R7)
    sort: list[SortSpec]
    fields: list[str] | None
