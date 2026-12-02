"""Constant-rate mean-life planning with declared stopping rules."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.stats import chi2

from planning import integer, percent_value

MAX_FAILURES = 1_000_000
SOLVES = ["Total exposure", "Mean-life lower bound", "Failures", "Confidence"]
ENDINGS = ["Fixed exposure", "Fixed failure count"]
INTERVALS = ["One-sided lower bound", "Two-sided interval"]
ASSUMPTIONS = [
    "MTTF assumes independent exponential lifetimes with a common constant failure rate. Count each unit only until its first failure or censoring; do not include time after failure.",
    "MTBF assumes a homogeneous Poisson failure process with a constant event rate. Pool operating time across comparable systems; exclude repair downtime.",
    "Total exposure is the sum of operating time across units. It is not the elapsed calendar duration, and failed units do not automatically contribute the full scheduled time.",
    "Declare the stopping rule before testing. Fixed exposure uses a predetermined operating-time limit; fixed failure count stops at a predetermined positive number of failures. Do not repeatedly check or extend a test until it passes.",
    "The target is a lower confidence bound on mean life, not a point estimate or a guaranteed lifetime. These calculations do not apply to changing failure rates, fitted Weibull shapes other than 1, or unmodeled acceleration.",
]


def positive(value, name):
    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, (int, float, np.number))
        or not np.isfinite(value)
        or not 1e-6 <= value <= 1e12
    ):
        raise ValueError(f"{name} must be between 0.000001 and 1,000,000,000,000.")
    return float(value)


def bound(exposure, failures, confidence, ending, interval):
    tail = (1 - confidence) / (2 if interval == "Two-sided interval" else 1)
    df = 2 * failures + (2 if ending == "Fixed exposure" else 0)
    return float(2 * exposure / chi2.isf(tail, df))


def maximum_failures(exposure, target, confidence, ending, interval):
    minimum = 0 if ending == "Fixed exposure" else 1

    def passes(count):
        # Equivalent chi-square/log formulas can differ by a few floating-point
        # ulps at an exact boundary. Keep the tolerance below input precision.
        return bound(exposure, count, confidence, ending, interval) >= target * (
            1 - 16 * np.finfo(float).eps
        )

    if not passes(minimum):
        raise ValueError(
            "The target cannot be met at this exposure, even at the minimum failure count. Increase exposure or reduce the target."
        )
    if passes(MAX_FAILURES + 1):
        raise ValueError(
            f"The calculated failure count exceeds the {MAX_FAILURES:,}-failure limit."
        )
    lo, hi = minimum, MAX_FAILURES + 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if passes(mid):
            lo = mid
        else:
            hi = mid
    return lo


@dataclass
class MeanResult:
    measure: str
    solve: str
    exposure: float
    failures: int
    confidence: float
    lower: float
    upper: float | None
    target: float | None
    point_estimate: float | None
    ending: str
    interval: str
    unit: str
    comparison: pd.DataFrame
    alternatives: pd.DataFrame
    notices: list
    workspace: str = "planning"
    kind: str = "mean_life"


def calculate_mean(settings):
    measure, solve = settings["mean_measure"], settings["mean_solve"]
    ending, interval = settings["mean_ending"], settings["mean_interval"]
    if (
        measure not in {"MTBF", "MTTF"}
        or solve not in SOLVES
        or ending not in ENDINGS
        or interval not in INTERVALS
    ):
        raise ValueError("Choose a supported mean-life calculation and test design.")
    target = (
        None
        if solve == "Mean-life lower bound"
        else positive(settings["mean_target"], f"Target {measure}")
    )
    exposure = (
        None
        if solve == "Total exposure"
        else positive(settings["mean_exposure"], "Total operating exposure")
    )
    failures = (
        None
        if solve == "Failures"
        else integer(
            settings["mean_failures"],
            "Failures",
            0 if ending == "Fixed exposure" else 1,
            MAX_FAILURES,
        )
    )
    confidence = (
        None if solve == "Confidence" else positive(settings["mean_confidence"], "Confidence") / 100
    )
    if confidence is not None and (not np.isfinite(confidence) or not 0.5 <= confidence < 1):
        raise ValueError("Confidence must be at least 50% and less than 100%.")
    notices = []
    if solve == "Failures":
        failures = maximum_failures(exposure, target, confidence, ending, interval)
    df = 2 * failures + (2 if ending == "Fixed exposure" else 0)
    sides = 2 if interval == "Two-sided interval" else 1
    if solve == "Total exposure":
        exposure = positive(
            float(target * chi2.isf((1 - confidence) / sides, df) / 2), "Required exposure"
        )
    elif solve == "Confidence":
        confidence = float(1 - sides * chi2.sf(2 * exposure / target, df))
        if confidence <= 0:
            raise ValueError(
                "No positive confidence level places the lower bound at this target. Increase exposure or reduce the target."
            )
        if confidence >= 1:
            raise ValueError(
                "Confidence is too close to 100% to resolve numerically. Reduce exposure or increase the target."
            )
        if confidence < 0.5:
            notices.append(
                "Calculated confidence is below 50%; the entered target is not supported at the usual 50% or higher confidence levels."
            )
    lower = bound(exposure, failures, confidence, ending, interval)
    upper = (
        float(2 * exposure / chi2.ppf((1 - confidence) / 2, 2 * failures))
        if interval == "Two-sided interval" and failures
        else None
    )
    point = exposure / failures if failures else None
    comparison = pd.DataFrame(
        [
            [
                "Measure",
                measure
                + " - "
                + (
                    "time to first failure"
                    if measure == "MTTF"
                    else "operating time between failures"
                ),
            ],
            [
                "Model",
                "Exponential lifetimes"
                if measure == "MTTF"
                else "Homogeneous Poisson failure process",
            ],
            ["Solve for", solve],
            ["Stopping rule", ending],
            ["Interval", interval],
            ["Total operating exposure", f"{exposure:.10g} {settings['mean_unit']}"],
            ["Failures", str(failures)],
            ["Confidence (%)", percent_value(confidence)],
            [measure + " lower bound", f"{lower:.10g} {settings['mean_unit']}"],
        ],
        columns=["Measure", "Value"],
    )
    extra = []
    if target is not None:
        extra.append(
            ["Target " + measure + " lower bound", f"{target:.10g} {settings['mean_unit']}"]
        )
    if interval == "Two-sided interval":
        extra.append(
            [
                measure + " upper bound",
                f"{upper:.10g} {settings['mean_unit']}"
                if upper is not None
                else "Unbounded (zero failures)",
            ]
        )
    if solve == "Mean-life lower bound":
        extra.append(
            [
                measure + " point estimate",
                f"{point:.10g} {settings['mean_unit']}"
                if point is not None
                else "No finite estimate (zero failures)",
            ]
        )
    comparison = pd.concat(
        [comparison, pd.DataFrame(extra, columns=comparison.columns)], ignore_index=True
    )
    minimum = 0 if ending == "Fixed exposure" else 1
    counts = sorted(
        set(range(minimum, 6))
        | {max(minimum, failures - 1), failures, min(MAX_FAILURES, failures + 1)}
    )
    alternatives = pd.DataFrame(
        {
            "Failures": counts,
            measure + " lower bound": [
                bound(exposure, f, confidence, ending, interval) for f in counts
            ],
        }
    )
    return MeanResult(
        measure,
        solve,
        exposure,
        failures,
        confidence,
        lower,
        upper,
        target,
        point,
        ending,
        interval,
        settings["mean_unit"],
        comparison,
        alternatives,
        notices,
    )


def mean_chart(result):
    exposures = np.linspace(result.exposure * 0.1, result.exposure * 2, 160)
    lower = (
        2
        * exposures
        / chi2.isf(
            (1 - result.confidence) / (2 if result.interval == "Two-sided interval" else 1),
            2 * result.failures + (2 if result.ending == "Fixed exposure" else 0),
        )
    )
    chart = go.Figure()
    chart.add_trace(
        go.Scatter(
            x=exposures,
            y=lower,
            mode="lines",
            name=f"{result.measure} lower bound",
            line=dict(color="#087f72", width=3),
        )
    )
    if result.target is not None:
        chart.add_trace(
            go.Scatter(
                x=[exposures[0], exposures[-1]],
                y=[result.target, result.target],
                mode="lines",
                name="Target",
                line=dict(color="#74857e", dash="dash"),
            )
        )
    chart.add_trace(
        go.Scatter(
            x=[result.exposure],
            y=[result.lower],
            mode="markers",
            name="Entered calculation",
            marker=dict(color="#c8803d", size=11),
        )
    )
    chart.update_layout(
        template="plotly_white",
        height=390,
        margin=dict(l=45, r=20, t=20, b=80),
        legend=dict(orientation="h", y=-0.22),
        xaxis=dict(
            title=f"Total operating exposure ({result.unit})", range=[0, float(exposures[-1])]
        ),
        yaxis=dict(
            title=f"{result.measure} lower bound ({result.unit})",
            range=[0, float(max(lower[-1], result.target or 0) * 1.08)],
        ),
    )
    return chart


def pack_mean(result):
    from snapshots import table

    fields = {k: v for k, v in vars(result).items() if k not in {"comparison", "alternatives"}}
    return {
        **fields,
        "schema": 1,
        "package_version": "0.9.0",
        "comparison": table(result.comparison),
        "alternatives": table(result.alternatives),
    }


def unpack_mean(payload):
    from snapshots import restore_table

    fields = {
        k: payload[k]
        for k in MeanResult.__dataclass_fields__
        if k not in {"comparison", "alternatives"}
    }
    return MeanResult(
        **fields,
        comparison=restore_table(payload["comparison"]),
        alternatives=restore_table(payload["alternatives"]),
    )


def mean_report_sections(run):
    from reports import static_chart

    result = unpack_mean(run["result"])
    return (
        result.comparison,
        static_chart(mean_chart(result)),
        [(f"Failure-count sensitivity ({result.unit})", result.alternatives)],
        result.notices + ASSUMPTIONS,
    )
