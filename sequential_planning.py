"""Bernoulli SPRT, matching reliability's Wald sequential sampling boundaries."""

import math
import re
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from planning import integer

MAX_SAMPLES = 10000
ASSUMPTIONS = [
    "Independent, representative units with a common mission success probability. Each observation is a completed pass/fail outcome; incomplete or censored units are not passes.",
    "Specify good and bad reliability levels, error-risk targets, mission, and outcome order before testing. The region between the two reliability levels is an indifference region.",
    "Wald boundaries use nominal error-risk targets. Discrete boundary overshoot means actual error probabilities can differ from those targets; these are not exact fixed-sample confidence intervals.",
    "Assess after each completed outcome in the predefined order. Stop at the first boundary crossing. Later recorded outcomes are retained for audit but do not change that decision.",
    "The chart range is a display setting, not a stopping limit. If resources run out while the decision is Continue, report an inconclusive test; do not force acceptance or rejection. No truncated or group-sequential design is implemented.",
]


def parse_outcomes(text):
    if not isinstance(text, str) or len(text) > 100000:
        raise ValueError("Enter at most 10,000 ordered pass/fail outcomes.")
    if not text.strip():
        return []
    tokens = re.split(r"[\s,;]+", text.strip())
    tokens = [token for token in tokens if token]
    mapping = {"p": 0, "pass": 0, "0": 0, "f": 1, "fail": 1, "failure": 1, "1": 1}
    if len(tokens) > MAX_SAMPLES:
        raise ValueError("Enter at most 10,000 ordered pass/fail outcomes.")
    outcomes = []
    for i, token in enumerate(tokens, 1):
        if token.lower() not in mapping:
            raise ValueError(
                f"Outcome {i}: use P/pass/0 or F/fail/1, separated by commas or spaces."
            )
        outcomes.append(mapping[token.lower()])
    return outcomes


def percent(value, name):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not np.isfinite(value)
        or not 0 < value < 100
    ):
        raise ValueError(f"{name} must be greater than 0% and less than 100%.")
    probability = value / 100
    if not 0 < probability < 1:
        raise ValueError(f"{name} is outside the supported numerical range.")
    return probability


@dataclass
class SequentialResult:
    good: float
    bad: float
    alpha: float
    beta: float
    decision: str
    stop_at: int | None
    entered: int
    tested: int
    failures: int
    outcomes: list[int]
    lower_log: float
    upper_log: float
    slope: float
    accept_intercept: float
    reject_intercept: float
    horizon: int
    comparison: pd.DataFrame
    boundaries: pd.DataFrame
    history: pd.DataFrame
    notices: list[str]
    workspace: str = "planning"
    kind: str = "sequential"


def calculate_sequential(settings):
    good, bad = (
        percent(settings["seq_good"], "Good reliability"),
        percent(settings["seq_bad"], "Bad reliability"),
    )
    alpha, beta = (
        percent(settings["seq_alpha"], "False rejection risk"),
        percent(settings["seq_beta"], "False acceptance risk"),
    )
    if not bad < good:
        raise ValueError("Good reliability must be higher than bad reliability.")
    if alpha >= 0.5 or beta >= 0.5:
        raise ValueError("Each error-risk target must be below 50%.")
    mission = settings["seq_mission"]
    if (
        not isinstance(mission, (int, float))
        or not np.isfinite(mission)
        or not 1e-6 <= mission <= 1e12
    ):
        raise ValueError("Mission duration must be between 0.000001 and 1,000,000,000,000.")
    if not settings["seq_criterion"].strip() or not settings["seq_conditions"].strip():
        raise ValueError("Enter the pass criterion and test conditions.")
    requested = integer(settings["seq_horizon"], "Chart range", 1, MAX_SAMPLES)
    outcomes = parse_outcomes(settings["seq_outcomes"])
    p1, p2 = 1 - good, 1 - bad
    pass_log = math.log(bad / good)
    fail_log = math.log(p2 / p1)
    denominator = fail_log - pass_log
    lower_log, upper_log = math.log(beta / (1 - alpha)), math.log((1 - beta) / alpha)
    slope = -pass_log / denominator
    accept_intercept, reject_intercept = lower_log / denominator, upper_log / denominator
    horizon = max(requested, len(outcomes))
    n = np.arange(horizon + 1)

    def integer_boundary(raw, rounder):
        # Preserve equality at a boundary despite floating-point log roundoff.
        nearest = np.rint(raw)
        raw = np.where(np.abs(raw - nearest) < 1e-12, nearest, raw)
        return rounder(raw).astype(int)

    accepts = integer_boundary(slope * n + accept_intercept, np.floor)
    rejects = integer_boundary(slope * n + reject_intercept, np.ceil)
    boundaries = pd.DataFrame(
        {
            "Units tested": n,
            "Accept if failures ≤": [
                int(a) if 0 <= a <= i else None for i, a in enumerate(accepts)
            ],
            "Reject if failures ≥": [
                int(r) if 0 <= r <= i else None for i, r in enumerate(rejects)
            ],
        }
    )
    stop_at, decision, failures = None, "Ready" if not outcomes else "Continue", 0
    rows = []
    for index, outcome in enumerate(outcomes, 1):
        failures += outcome
        llr = failures * fail_log + (index - failures) * pass_log
        if stop_at is None:
            status = (
                "Accept"
                if failures <= accepts[index]
                else "Reject"
                if failures >= rejects[index]
                else "Continue"
            )
            if status != "Continue":
                stop_at, decision = index, status
        else:
            status = "After stop (excluded)"
        rows.append([index, "Fail" if outcome else "Pass", failures, llr, status])
    tested = stop_at or len(outcomes)
    failures = sum(outcomes[:tested])
    notices = []
    if stop_at is not None and len(outcomes) > stop_at:
        notices.append(
            f"The test stopped at unit {stop_at}. {len(outcomes) - stop_at} later outcomes are excluded from the decision."
        )
    if tested == MAX_SAMPLES and decision == "Continue":
        notices.append(
            "The app’s 10,000-outcome limit has been reached without a decision. Report inconclusive; do not force acceptance or rejection."
        )
    history = pd.DataFrame(
        rows, columns=["Unit", "Outcome", "Cumulative failures", "Log likelihood ratio", "Decision"]
    )
    comparison = pd.DataFrame(
        [
            ["Method", "Bernoulli sequential probability ratio test"],
            ["Decision", decision],
            ["Decision at unit", str(stop_at) if stop_at else "No boundary crossed"],
            ["Units assessed", str(tested)],
            ["Failures assessed", str(failures)],
            ["Outcomes entered", str(len(outcomes))],
            ["Good reliability (%)", f"{good * 100:g}"],
            ["Bad reliability (%)", f"{bad * 100:g}"],
            ["False rejection target (%)", f"{alpha * 100:g}"],
            ["False acceptance target (%)", f"{beta * 100:g}"],
            ["Mission per unit", f"{mission:g} {settings['seq_unit']}"],
            ["Test conditions", settings["seq_conditions"]],
            ["Pass criterion", settings["seq_criterion"]],
        ],
        columns=["Measure", "Value"],
    )
    return SequentialResult(
        good,
        bad,
        alpha,
        beta,
        decision,
        stop_at,
        len(outcomes),
        tested,
        failures,
        outcomes,
        lower_log,
        upper_log,
        slope,
        accept_intercept,
        reject_intercept,
        horizon,
        comparison,
        boundaries,
        history,
        notices,
    )


def sequential_chart(result):
    # Exact continuous boundaries; the table supplies integer acceptance counts.
    n = np.arange(result.horizon + 1)
    accept = result.slope * n + result.accept_intercept
    reject = result.slope * n + result.reject_intercept
    visible = (accept >= 0) & (accept <= n)
    chart = go.Figure()
    start = -result.accept_intercept / result.slope
    ax = np.r_[start, n[visible]] if start <= result.horizon else np.array([])
    chart.add_trace(
        go.Scatter(
            x=ax,
            y=result.slope * ax + result.accept_intercept,
            mode="lines",
            name="Accept at or below",
            line=dict(color="#087f72", width=2),
        )
    )
    chart.add_trace(
        go.Scatter(
            x=n,
            y=reject,
            mode="lines",
            name="Reject at or above",
            line=dict(color="#b54437", width=2),
        )
    )
    if result.tested:
        x = np.arange(result.tested + 1)
        y = np.r_[0, np.cumsum(result.outcomes[: result.tested])]
        chart.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="lines+markers",
                name="Observed outcomes",
                line=dict(color="#243a53", width=2),
                marker=dict(size=5),
            )
        )
        if result.stop_at:
            chart.add_trace(
                go.Scatter(
                    x=[result.stop_at],
                    y=[result.failures],
                    mode="markers",
                    name=result.decision + " decision",
                    marker=dict(size=12, color="#c8803d"),
                )
            )
    top = max(2, float(reject[-1]) + 1, result.failures + 1)
    chart.update_layout(
        template="plotly_white",
        height=410,
        margin=dict(l=45, r=20, t=20, b=80),
        legend=dict(orientation="h", y=-0.22),
        xaxis=dict(title="Completed units in test order", range=[0, result.horizon]),
        yaxis=dict(title="Cumulative failures", range=[-0.25, top]),
    )
    return chart


def pack_sequential(result):
    from snapshots import table

    tables = {"comparison", "boundaries", "history"}
    fields = {k: v for k, v in vars(result).items() if k not in tables}
    return {
        **fields,
        "schema": 1,
        "package_version": "0.9.0",
        **{k: table(getattr(result, k)) for k in tables},
    }


def unpack_sequential(payload) -> SequentialResult:
    from snapshots import restore_table

    tables = {"comparison", "boundaries", "history"}
    fields = {k: payload[k] for k in SequentialResult.__dataclass_fields__ if k not in tables}
    return SequentialResult(
        **fields,
        comparison=restore_table(payload["comparison"]),
        boundaries=restore_table(payload["boundaries"]),
        history=restore_table(payload["history"]),
    )


def sequential_report_sections(run):
    from reports import static_chart

    result = unpack_sequential(run["result"])
    # Keep printable reports bounded; the full ordered record is in the ZIP.
    selected = sorted(
        set(range(min(11, result.horizon + 1)))
        | set(range(max(0, result.tested - 3), min(result.horizon, result.tested + 3) + 1))
    )
    tables = [("Decision thresholds (selected rows)", result.boundaries.iloc[selected])]
    if not result.history.empty:
        tables.append(
            ("Ordered outcomes (last 20 assessed)", result.history.iloc[: result.tested].tail(20))
        )
    return (
        result.comparison,
        static_chart(sequential_chart(result)),
        tables,
        result.notices + ASSUMPTIONS,
    )
