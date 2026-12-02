"""Validated life-percentile controls shared by the UI and fitting adapter."""

import re

import numpy as np
from numpy.typing import ArrayLike

ESTIMATE_DEFAULTS = {"life_percentiles": "10, 50, 90"}
CI_ORIENTATIONS = ["Reliability", "Time"]


def validate_quantiles(values: ArrayLike) -> list[float]:
    try:
        q = np.asarray(values, dtype=float)
    except (TypeError, ValueError):
        raise ValueError(
            "Enter numeric life percentiles between 0 and 100, excluding the endpoints."
        ) from None
    if (
        q.ndim != 1
        or not 1 <= q.size <= 20
        or not np.all(np.isfinite(q))
        or np.any((q <= 0) | (q >= 1))
    ):
        raise ValueError("Enter 1–20 life percentiles between 0 and 100, excluding the endpoints.")
    return np.unique(q).tolist()


def parse_percentiles(text: str) -> list[float]:
    """Accept percentages (with optional B/% notation), never fractions by guess."""
    tokens = re.split(r"[,;\s]+", text.strip())
    try:
        values = [
            float(re.sub(r"^B", "", token, flags=re.I).removesuffix("%")) / 100 for token in tokens
        ]
    except ValueError:
        raise ValueError(
            "Enter life percentiles such as 1, 5, 10, 50, 90 (B1 and 5% also work)."
        ) from None
    return validate_quantiles(values)


def confidence_label(confidence: float) -> str:
    return f"{100 * confidence:.6g}%"
