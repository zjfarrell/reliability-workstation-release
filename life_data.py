"""Counted observations: preserve source rows, expand only at calculation boundaries."""

import numpy as np
import pandas as pd

MAX_OBSERVATIONS = 10000


def with_counts(frame):
    """Legacy two-column data mean one unit per row; explicit blanks stay blank."""
    data = frame.copy()
    if "Count" not in data:
        data["Count"] = pd.Series(1, index=data.index, dtype="int64")
    return data


def rows_frame(rows):
    # Don't select just Time/Status: doing so would silently discard counts.
    return with_counts(pd.DataFrame(rows) if rows else pd.DataFrame(columns=["Time", "Status"]))


def validated_counts(frame):
    counts = pd.to_numeric(with_counts(frame).Count, errors="coerce")
    values = counts.to_numpy(dtype=float)
    bad = (
        ~np.isfinite(values)
        | (values < 1)
        | (values > MAX_OBSERVATIONS)
        | (values != np.floor(values))
    )
    # Booleans are not observation counts, even though Python treats them as ints.
    bad |= (
        with_counts(frame).Count.map(lambda x: isinstance(x, (bool, np.bool_))).to_numpy(dtype=bool)
    )
    if bad.any():
        rows = ", ".join(str(i + 1) for i in np.flatnonzero(bad)[:8])
        raise ValueError(
            f"Count must be a whole number from 1 to {MAX_OBSERVATIONS:,}. Check data row(s): {rows}."
        )
    if counts.sum() > MAX_OBSERVATIONS:
        raise ValueError(
            f"Use at most {MAX_OBSERVATIONS:,} total observations (sum of Count) in this version."
        )
    return counts.astype("int64")


def observation_totals(data):
    counts = validated_counts(data)
    failed = int(counts[data.Status == "Failed"].sum())
    total = int(counts.sum())
    return total, failed, total - failed


def event_times(data):
    """Bound expansion before allocating, including when rebuilding old reports."""
    counts = validated_counts(data)
    failed = data.Status == "Failed"
    return (
        np.repeat(data.loc[failed, "Time"].to_numpy(dtype=float), counts[failed]),
        np.repeat(data.loc[~failed, "Time"].to_numpy(dtype=float), counts[~failed]),
    )


def grouped_example():
    return pd.DataFrame(
        {
            "Time": [230, 560, 880, 1160, 1530, 2050, 900, 1500, 2100],
            "Status": ["Failed"] * 6 + ["Censored"] * 3,
            "Count": [1, 2, 4, 5, 4, 2, 1, 2, 3],
        }
    )


def map_import(frame, time_col, status_col=None, count_col=None):
    """Explicit column selection; never infer the meaning of numeric status codes."""
    return pd.DataFrame(
        {
            "Time": frame[time_col],
            "Status": frame[status_col] if status_col is not None else "Failed",
            "Count": frame[count_col] if count_col is not None else 1,
        }
    )
