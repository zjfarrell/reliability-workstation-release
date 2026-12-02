"""Zero-failure Weibull exposure plans, conditional on shape and acceleration."""

import math
from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from planning import MAX_UNITS, integer, percent_value, probabilities

DURATION_ASSUMPTIONS = [
    "Independent new units, a two-parameter Weibull lifetime model, equal planned exposure per unit, and zero observed failures.",
    "Weibull shape is treated as known. When selected from a saved fit, its estimation uncertainty is not included in the confidence claim.",
    "ALT acceleration is a fixed characteristic-life ratio between the use and test conditions. It assumes constant stresses and an unchanged failure mechanism and Weibull shape; fitted acceleration uncertainty is excluded.",
    "Fix the units, duration, stresses, and zero-failure rule before testing. A failure invalidates this acceptance rule; do not extend or repeatedly check the test until it passes.",
    "Every unit must complete the planned exposure. Historical data are not pooled into the new test. The saved Weibull scale is not used as evidence; a life-data fit supplies shape only, and an ALT fit also supplies the acceleration factor.",
]


def positive(value, name):
    if (
        value is None
        or not isinstance(value, (int, float, np.number))
        or not np.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be a finite number greater than zero.")
    return float(value)


def source_from_run(run, model):
    from model_library import duration_source, reference

    return duration_source(reference(run, model))


def saved_sources(runs):
    """Latest compatible saved version per analysis/model; pinned versions stay separate."""
    from source_tracking import latest_runs

    runs = latest_runs(runs)
    sources, seen = {}, set()
    for run in runs:
        for name in run["result"].get("fits", {}):
            identity = (run["analysis_id"], name)
            if identity in seen:
                continue
            try:
                source = source_from_run(run, name)
            except (ValueError, KeyError):
                continue
            seen.add(identity)
            sources[source_key(source)] = source
    return sources


def source_key(source):
    return source["run_id"] + " / " + source["model"]


def shape_and_acceleration(settings):
    source = settings.get("duration_source")
    if source is None:
        if settings.get("duration_source_mode") != "Assumed shape":
            raise ValueError("Select a saved Weibull fit or enter an assumed shape.")
        return positive(settings["duration_beta"], "Weibull shape"), 1.0, []
    shape = positive(source["parameters"]["beta"], "Saved Weibull shape")
    if settings["unit"] != source["unit"]:
        raise ValueError("Mission and test duration must use the saved model’s time unit.")
    if source["kind"] == "life":
        return shape, 1.0, []
    from alt import ALTModel, outside_test_region, stress_values

    saved = source["settings"]
    second = saved.get("stress_unit2")

    def condition(prefix):
        first = float(stress_values(settings[prefix], saved["stress_unit"]))
        return (
            [first, float(stress_values(settings[prefix + "2"], second))]
            if second is not None
            else first
        )

    model = ALTModel(
        source["model"], source["parameters"], None, pd.DataFrame(), pd.DataFrame(), "Saved fit"
    )
    use, _ = model.loglife(condition("duration_use_stress"))
    test, _ = model.loglife(condition("duration_test_stress"))
    with np.errstate(over="ignore", under="ignore"):
        acceleration = float(np.exp(use - test))
    positive(acceleration, "Acceleration factor")
    data = pd.DataFrame(source["stresses"])
    notices = []
    for label, prefix in [("Use", "duration_use_stress"), ("Test", "duration_test_stress")]:
        view = {"use_stress": settings[prefix], "use_stress2": settings[prefix + "2"]}
        if outside_test_region(data, view):
            notices.append(
                f"{label} condition is outside the saved fit’s tested stress region; acceleration is extrapolated."
            )
    return shape, acceleration, notices


def required_duration(units, mission, shape, acceleration, reliability, confidence):
    log_time = (
        math.log(mission)
        - math.log(acceleration)
        + (math.log(math.log1p(-confidence) / math.log(reliability)) - np.log(units)) / shape
    )
    with np.errstate(over="ignore", under="ignore"):
        duration = np.exp(log_time)
    return duration


@dataclass
class DurationResult:
    units: int
    duration: float
    mission: float
    shape: float
    acceleration: float
    reliability: float
    confidence: float
    lower_bound: float
    source: dict | None
    comparison: pd.DataFrame
    alternatives: pd.DataFrame
    notices: list
    unit: str
    workspace: str = "planning"
    kind: str = "duration"


def calculate_duration(settings):
    reliability, confidence = settings["reliability"] / 100, settings["confidence"] / 100
    probabilities(reliability, confidence)
    mission = positive(settings["mission"], "Mission duration")
    if not settings["criterion"].strip() or not settings["conditions"].strip():
        raise ValueError("Enter the pass criterion and test conditions.")
    shape, acceleration, notices = shape_and_acceleration(settings)
    log_k = math.log(math.log1p(-confidence) / math.log(reliability))
    if settings["duration_solve"] == "Test duration":
        units = integer(settings["duration_units"], "Test units", 1)
        duration = float(
            required_duration(units, mission, shape, acceleration, reliability, confidence)
        )
    elif settings["duration_solve"] == "Sample size":
        duration = positive(settings["duration_time"], "Test duration per unit")
        log_per_unit = shape * (math.log(acceleration) + math.log(duration) - math.log(mission))
        if log_k - log_per_unit > math.log(MAX_UNITS):
            raise ValueError(
                f"The required sample exceeds {MAX_UNITS:,} units. Increase duration or adjust the targets."
            )
        units = max(1, math.ceil(math.exp(log_k - log_per_unit)))
        # Verify the integer against the log-exposure inequality after rounding.
        if math.log(units) + log_per_unit < log_k:
            units += 1
        if units > 1 and math.log(units - 1) + log_per_unit >= log_k:
            units -= 1
        integer(units, "Required units", 1)
    else:
        raise ValueError("Choose test duration or sample size to solve for.")
    positive(duration, "Required duration")
    if not 1e-6 <= duration <= 1e12:
        raise ValueError(
            "Test duration is outside the supported range (0.000001 to 1,000,000,000,000 time units)."
        )
    log_exposure = math.log(units) + shape * (
        math.log(acceleration) + math.log(duration) - math.log(mission)
    )
    with np.errstate(over="ignore", under="ignore"):
        lower = float(np.exp(-np.exp(math.log(-math.log1p(-confidence)) - log_exposure)))
    source = deepcopy(settings.get("duration_source"))
    source_name = (
        (source["analysis_name"] + " / " + source["model"]) if source else "Assumed Weibull shape"
    )
    comparison = pd.DataFrame(
        [
            ["Method", "Zero-failure Weibull exposure"],
            ["Source", source_name],
            ["Solve for", settings["duration_solve"]],
            ["Test units", str(units)],
            ["Test duration per unit", f"{duration:.10g} {settings['unit']}"],
            ["Use mission", f"{mission:.10g} {settings['unit']}"],
            ["Allowed failures", "0"],
            ["Weibull shape (fixed)", f"{shape:.10g}"],
            ["Acceleration factor (fixed)", f"{acceleration:.10g}"],
            ["Target reliability (%)", percent_value(reliability)],
            ["Conditional confidence (%)", percent_value(confidence)],
            ["Conditional reliability lower bound (%)", percent_value(lower)],
        ],
        columns=["Measure", "Value"],
    )
    counts = sorted(
        set(
            [1, 2, 5, 10, 20, 50, 100, units]
            + [max(1, min(MAX_UNITS, round(units * f))) for f in [0.25, 0.5, 2, 4]]
        )
    )
    times = required_duration(
        np.asarray(counts), mission, shape, acceleration, reliability, confidence
    )
    alternatives = pd.DataFrame({"Test units": counts, "Duration per unit": times})
    alternatives = alternatives[np.isfinite(times) & (times >= 1e-6) & (times <= 1e12)].reset_index(
        drop=True
    )
    return DurationResult(
        units,
        duration,
        mission,
        shape,
        acceleration,
        reliability,
        confidence,
        lower,
        source,
        comparison,
        alternatives,
        notices,
        settings["unit"],
    )


def duration_chart(result):
    low = max(1, math.floor(result.units / 10))
    high = min(MAX_UNITS, max(low + 1, result.units * 10))
    counts = np.unique(np.r_[np.geomspace(low, high, 180).round().astype(int), result.units])
    times = required_duration(
        counts,
        result.mission,
        result.shape,
        result.acceleration,
        result.reliability,
        result.confidence,
    )
    valid = np.isfinite(times) & (times >= 1e-6) & (times <= 1e12)
    counts, times = counts[valid], times[valid]
    ticks = [
        m * 10**power
        for power in range(int(math.log10(counts.min())), int(math.log10(counts.max())) + 1)
        for m in (1, 2, 5)
        if counts.min() <= m * 10**power <= counts.max()
    ]
    if not ticks:
        ticks = [result.units]
    chart = go.Figure()
    chart.add_trace(
        go.Scatter(
            x=counts,
            y=times,
            mode="lines",
            name="Zero-failure plans",
            line=dict(color="#087f72", width=3),
            hovertemplate="Units: %{x:,.0f}<br>Duration per unit: %{y:,.6g} "
            + result.unit
            + "<extra></extra>",
        )
    )
    chart.add_trace(
        go.Scatter(
            x=[result.units],
            y=[result.duration],
            mode="markers",
            name="Selected plan",
            marker=dict(color="#c8803d", size=11),
        )
    )
    chart.update_layout(
        template="plotly_white",
        height=390,
        margin=dict(l=45, r=20, t=20, b=80),
        legend=dict(orientation="h", y=-0.22),
        xaxis=dict(
            title="Number of test units · log scale",
            type="log",
            tickvals=ticks,
            ticktext=[f"{n:,}" for n in ticks],
            range=[math.log10(counts.min()) - 0.04, math.log10(counts.max()) + 0.04],
        ),
        yaxis=dict(
            title=f"Duration per unit ({result.unit}) · log scale",
            type="log",
            range=[math.log10(times.min()) - 0.04, math.log10(times.max()) + 0.04],
        ),
    )
    return chart


def pack_duration(result):
    from snapshots import table

    values = {k: v for k, v in vars(result).items() if k not in {"comparison", "alternatives"}}
    return {
        **values,
        "schema": 1,
        "package_version": "0.9.0",
        "comparison": table(result.comparison),
        "alternatives": table(result.alternatives),
    }


def unpack_duration(payload):
    from snapshots import restore_table

    values = {
        key: payload[key]
        for key in DurationResult.__dataclass_fields__
        if key not in {"comparison", "alternatives"}
    }
    return DurationResult(
        **values,
        comparison=restore_table(payload["comparison"]),
        alternatives=restore_table(payload["alternatives"]),
    )


def duration_report_sections(run):
    from reports import static_chart
    from stress_units import stress_label

    result = unpack_duration(run["result"])
    settings = run["settings"]
    summary = result.comparison.copy()
    extra = [["Test conditions", settings["conditions"]], ["Pass criterion", settings["criterion"]]]
    tables = [(f"Units versus duration ({result.unit} per unit)", result.alternatives)]
    if result.source:
        tables.append(
            (
                "Source fit",
                pd.DataFrame(
                    [
                        ["Source run", result.source["run_id"]],
                        ["Source saved", result.source["saved_at"]],
                    ],
                    columns=summary.columns,
                ),
            )
        )
        if result.source["kind"] == "alt":
            for suffix in ("", "2") if result.source["settings"].get("stress_unit2") else ("",):
                label = stress_label(result.source["settings"], bool(suffix))
                extra += [
                    ["Use " + label, f"{settings['duration_use_stress' + suffix]:g}"],
                    ["Test " + label, f"{settings['duration_test_stress' + suffix]:g}"],
                ]
    summary = pd.concat([summary, pd.DataFrame(extra, columns=summary.columns)], ignore_index=True)
    return (
        summary,
        static_chart(duration_chart(result)),
        tables,
        result.notices + DURATION_ASSUMPTIONS,
    )
