"""Result-set scores and the latency percentile used by the benchmark."""

from __future__ import annotations

import math
from collections.abc import Sequence

from pydantic import BaseModel


class SetScores(BaseModel):
    exact: bool
    precision: float
    recall: float
    f1: float
    jaccard: float


ZERO = SetScores(exact=False, precision=0.0, recall=0.0, f1=0.0, jaccard=0.0)


def set_scores(gold: set[str], pred: set[str]) -> SetScores:
    """Compare document-ID sets.

    Conventions: both empty scores 1.0 everywhere (an exact match). If exactly one side is
    empty there is no overlap, so precision, recall, F1 and Jaccard are all 0.
    """
    if not gold and not pred:
        return SetScores(exact=True, precision=1.0, recall=1.0, f1=1.0, jaccard=1.0)
    if not gold or not pred:
        return ZERO
    tp = len(gold & pred)
    precision = tp / len(pred)
    recall = tp / len(gold)
    f1 = 0.0 if tp == 0 else 2 * precision * recall / (precision + recall)
    jaccard = tp / len(gold | pred)
    return SetScores(exact=gold == pred, precision=precision, recall=recall, f1=f1, jaccard=jaccard)


def percentile(values: Sequence[float], p: float) -> float | None:
    """Nearest-rank percentile: the smallest value with at least ``p``% of values at or below
    it. ``p=0`` gives the minimum; an empty input gives None."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]
