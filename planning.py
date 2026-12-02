"""Fixed-sample, exact-binomial reliability demonstration plans."""

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from reliability.Reliability_testing import sample_size_no_failures
from scipy.stats import beta, binom

MAX_UNITS = 10_000_000
DURATION_DEFAULTS = {
    "duration_source": None,
    "duration_source_mode": "Saved analysis",
    "duration_solve": "Test duration",
    "duration_units": 10,
    "duration_time": 1000.0,
    "duration_beta": 1.0,
    "duration_use_stress": 25.0,
    "duration_use_stress2": 50.0,
    "duration_test_stress": 90.0,
    "duration_test_stress2": 85.0,
}
MEAN_DEFAULTS = {
    "mean_measure": "MTTF",
    "mean_solve": "Total exposure",
    "mean_target": 1000.0,
    "mean_exposure": 10000.0,
    "mean_failures": 0,
    "mean_confidence": 90.0,
    "mean_ending": "Fixed exposure",
    "mean_interval": "One-sided lower bound",
    "mean_unit": "hours",
}
SEQUENTIAL_DEFAULTS = {
    "seq_good": 99.0,
    "seq_bad": 90.0,
    "seq_alpha": 5.0,
    "seq_beta": 10.0,
    "seq_outcomes": "",
    "seq_horizon": 100,
    "seq_mission": 1000.0,
    "seq_unit": "hours",
    "seq_criterion": "Operates throughout the specified mission.",
    "seq_conditions": "Normal use",
}
PLAN_SETTINGS = {
    "mode": "Plan a test",
    "reliability": 95.0,
    "confidence": 90.0,
    "mission_profile_source": None,
    "mission_ref": None,
    "allowed_failures": 0,
    "sample_size": 45,
    "observed_failures": 0,
    "mission": 1000.0,
    "unit": "hours",
    "conditions": "Normal use",
    "criterion": "Operates throughout the specified mission.",
    **DURATION_DEFAULTS,
    **MEAN_DEFAULTS,
    **SEQUENTIAL_DEFAULTS,
}
PLAN_VIEW = {"selected": "Exact binomial", "plot_view": "Chance of passing"}
ASSUMPTIONS = [
    "Independent, representative units with the same probability of completing the specified mission.",
    "Fix the sample size and allowed failures before testing. Count every planned unit as pass or fail; incomplete observations are not passes.",
    "Assess the fixed sample once. Repeated checks or adding units until the test passes require a different test design.",
    "The bound is one-sided and exact (Clopper-Pearson). Mission duration defines a pass; this calculation does not trade longer testing for fewer units or apply an acceleration model.",
]


def percent_value(value):
    """Six decimal places without presenting a rounded probability as certainty."""
    if value < 1 and value * 100 >= 99.9999995:
        return ">99.999999"
    return f"{value * 100:.6f}".rstrip("0").rstrip(".")


def failure_count(value):
    return f"{value:,} failure" + ("" if value == 1 else "s")


def integer(value, name, minimum=0, maximum=MAX_UNITS):
    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, (int, np.integer))
        or not minimum <= value <= maximum
    ):
        raise ValueError(f"{name} must be a whole number from {minimum:,} to {maximum:,}.")
    return int(value)


def probabilities(reliability, confidence):
    if not np.isfinite(reliability) or not 0 < reliability < 1:
        raise ValueError("Target reliability must be greater than 0% and less than 100%.")
    if not np.isfinite(confidence) or not 0.5 <= confidence < 1:
        raise ValueError("Confidence must be at least 50% and less than 100%.")


def required_units(reliability, confidence, failures):
    probabilities(reliability, confidence)
    failures = integer(failures, "Allowed failures", maximum=1000)
    cutoff = math.log1p(-confidence)

    def passes(n):
        return binom.logcdf(failures, n, 1 - reliability) <= cutoff

    # Use the upstream zero-failure planner for one full mission. Correct the
    # rounded integer against the exact tail criterion, including boundary cases.
    initial = sample_size_no_failures(reliability, CI=confidence, print_results=False)
    lo, hi = failures, min(MAX_UNITS, max(failures + 1, initial))
    while not passes(hi) and hi < MAX_UNITS:
        lo, hi = hi, min(MAX_UNITS, hi * 2)
    if not passes(hi):
        raise ValueError(
            f"This plan requires more than {MAX_UNITS:,} units. Reduce the targets or allowed failures."
        )
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if passes(mid):
            hi = mid
        else:
            lo = mid
    return hi


def lower_reliability(n, failures, confidence):
    integer(n, "Units tested", 1)
    integer(failures, "Failures", maximum=n)
    probabilities(0.5, confidence)
    return 0.0 if failures == n else float(beta.ppf(1 - confidence, n - failures, failures + 1))


@dataclass
class PlanResult:
    units: int
    failures: int
    reliability: float
    confidence: float
    lower_bound: float
    target_confidence: float
    demonstrated: bool
    mode: str
    comparison: pd.DataFrame
    alternatives: pd.DataFrame
    workspace: str = "planning"


def calculate_plan(settings):
    mode = settings["mode"]
    if mode not in {"Plan a test", "Evaluate a test"}:
        raise ValueError("Choose a supported planning mode.")
    reliability, confidence = settings["reliability"] / 100, settings["confidence"] / 100
    probabilities(reliability, confidence)
    if (
        settings["mission"] is None
        or not np.isfinite(settings["mission"])
        or settings["mission"] <= 0
    ):
        raise ValueError("Mission duration must be greater than zero.")
    if not settings["criterion"].strip() or not settings["conditions"].strip():
        raise ValueError("Enter the pass criterion and test conditions.")
    if mode == "Plan a test":
        failures = settings["allowed_failures"]
        units = required_units(reliability, confidence, failures)
    else:
        units = integer(settings["sample_size"], "Units tested", 1)
        failures = integer(settings["observed_failures"], "Observed failures", maximum=units)
    lower = lower_reliability(units, failures, confidence)
    achieved = float(binom.sf(failures, units, 1 - reliability))
    demonstrated = bool(binom.logcdf(failures, units, 1 - reliability) <= math.log1p(-confidence))
    summary = pd.DataFrame(
        [
            ["Mode", mode],
            ["Units", units],
            ["Allowed failures" if mode == "Plan a test" else "Observed failures", failures],
            ["Target reliability (%)", percent_value(reliability)],
            ["One-sided confidence (%)", percent_value(confidence)],
            ["Reliability lower bound (%)", percent_value(lower)],
        ],
        columns=["Measure", "Value"],
    ).astype(str)
    options = sorted(set(range(6)) | {max(0, failures - 1), failures, failures + 1})
    alternatives = []
    for f in options:
        if mode == "Plan a test":
            if f > 1000:
                continue
            try:
                n = required_units(reliability, confidence, f)
            except ValueError:
                n = None
            alternatives.append({"Allowed failures": f, "Required units": n})
        elif f <= units:
            alternatives.append(
                {
                    "Observed failures": f,
                    "Reliability lower bound (%)": lower_reliability(units, f, confidence) * 100,
                }
            )
    return PlanResult(
        units,
        failures,
        reliability,
        confidence,
        lower,
        achieved,
        demonstrated,
        mode,
        summary,
        pd.DataFrame(alternatives),
    )


def plan_chart(result):
    low = max(0.0, 1 - 6 * (1 - result.reliability))
    x = np.unique(np.r_[np.linspace(low, 1.0, 300), result.reliability])
    y = binom.cdf(result.failures, result.units, 1 - x)
    chart = go.Figure()
    chart.add_trace(
        go.Scatter(
            x=x,
            y=y,
            mode="lines",
            name=f"At most {failure_count(result.failures)} in {result.units:,} units",
            line=dict(color="#087f72", width=3),
            hovertemplate="Actual reliability: %{x:.3%}<br>Chance of passing: %{y:.3%}<extra></extra>",
        )
    )
    chart.add_trace(
        go.Scatter(
            x=[result.reliability],
            y=[float(binom.cdf(result.failures, result.units, 1 - result.reliability))],
            mode="markers",
            name="At target reliability",
            marker=dict(color="#c8803d", size=10),
        )
    )
    ticks = np.linspace(low, 1, 6)
    decimals = max(0, math.ceil(-math.log10((1 - low) * 100)) + 1)
    chart.update_layout(
        template="plotly_white",
        height=390,
        margin=dict(l=45, r=20, t=20, b=80),
        legend=dict(orientation="h", y=-0.22),
        xaxis=dict(
            title="Actual mission reliability",
            range=[low, 1],
            tickvals=ticks,
            ticktext=[f"{v:.{decimals}%}" for v in ticks],
        ),
        yaxis=dict(title="Probability of passing", range=[0, 1.02], tickformat=".0%"),
    )
    return chart


def pack_plan(result):
    if getattr(result, "kind", None) == "sequential":
        from sequential_planning import pack_sequential

        return pack_sequential(result)
    if getattr(result, "kind", None) == "mean_life":
        from mean_planning import pack_mean

        return pack_mean(result)
    if getattr(result, "kind", None) == "duration":
        from duration_planning import pack_duration

        return pack_duration(result)
    from snapshots import table

    payload = {
        key: value
        for key, value in vars(result).items()
        if key not in {"comparison", "alternatives"}
    }
    return {
        **payload,
        "schema": 1,
        "package_version": "0.9.0",
        "comparison": table(result.comparison),
        "alternatives": table(result.alternatives),
    }


def unpack_plan(payload):
    if payload.get("kind") == "sequential":
        from sequential_planning import unpack_sequential

        return unpack_sequential(payload)
    if payload.get("kind") == "mean_life":
        from mean_planning import unpack_mean

        return unpack_mean(payload)
    if payload.get("kind") == "duration":
        from duration_planning import unpack_duration

        return unpack_duration(payload)
    from snapshots import restore_table

    values = {
        key: payload[key]
        for key in PlanResult.__dataclass_fields__
        if key not in {"comparison", "alternatives"}
    }
    return PlanResult(
        **values,
        comparison=restore_table(payload["comparison"]).astype(str),
        alternatives=restore_table(payload["alternatives"]),
    )


def plan_report_sections(run):
    if run["result"].get("kind") == "sequential":
        from sequential_planning import sequential_report_sections

        return sequential_report_sections(run)
    if run["result"].get("kind") == "mean_life":
        from mean_planning import mean_report_sections

        return mean_report_sections(run)
    if run["result"].get("kind") == "duration":
        from duration_planning import duration_report_sections

        return duration_report_sections(run)
    from reports import static_chart

    result = unpack_plan(run["result"])
    settings = run["settings"]
    summary = result.comparison.copy()
    extras = [
        ["Mission per unit", f"{settings['mission']:g} {settings['unit']}"],
        ["Test conditions", settings["conditions"]],
        ["Pass criterion", settings["criterion"]],
        [
            "Decision",
            f"Test {result.units:,} units; allow at most {failure_count(result.failures)}."
            if result.mode == "Plan a test"
            else "Target demonstrated"
            if result.demonstrated
            else "Target not demonstrated",
        ],
    ]
    summary = pd.concat([summary, pd.DataFrame(extras, columns=summary.columns)], ignore_index=True)
    notes = list(ASSUMPTIONS)
    notes.append(
        "The curve shows the probability of meeting the displayed failure threshold at each actual reliability; it is not the confidence level. For evaluated results the threshold equals the observed failure count, not a reconstructed predeclared plan."
    )
    alternatives = result.alternatives.copy()
    if "Reliability lower bound (%)" in alternatives:
        alternatives["Reliability lower bound (%)"] = alternatives[
            "Reliability lower bound (%)"
        ].map(lambda v: percent_value(v / 100))
    tables = [
        (
            "Sample-size alternatives"
            if result.mode == "Plan a test"
            else "Failure-count sensitivity",
            alternatives,
        )
    ]
    cited = settings.get("mission_ref")
    if cited:
        tables.append(
            (
                "Mission " + cited["name"] + " · v" + str(cited["version"]),
                pd.DataFrame(cited["phases"]).rename(
                    columns={"name": "Phase", "duration": "Duration", "unit": "Unit"}
                ),
            )
        )
        notes.append(
            f"Operating life is mission {cited['name']} (version {cited['version']}): every phase, "
            f"{cited['length']:g} {settings['unit']} in all. The sample size uses the entered target "
            "reliability; phase modes and profiles are not modelled by the test."
        )
    source = settings.get("mission_profile_source")
    if source:
        from mission_workspace import profile_frame

        tables.append(("Pinned mission profile", profile_frame(source["profile"])))
        notes.append(
            "Mission protocol: "
            + source["profile"]["name"]
            + "; "
            + str(source["repetitions"])
            + " chronological repetitions. Run "
            + source["run_id"]
            + ". The sample-size calculation uses the target reliability, not the source model prediction."
        )
    return summary, static_chart(plan_chart(result)), tables, notes
