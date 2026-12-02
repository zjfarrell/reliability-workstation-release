"""Fatigue S-N curves and deterministic Palmgren-Miner load spectra."""

import io
from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.stats import t

MODELS = ["Basquin (log–log)", "Semi-log (library S–N)"]
COLUMNS = ["Stress", "Cycles", "Status"]
SPECTRUM_COLUMNS = ["Stress", "Cycles"]
EXAMPLE = [
    {"Stress": s, "Cycles": n, "Status": "Failure"}
    for s, n in zip(
        [340, 300, 290, 275, 260, 255, 250, 235, 230, 220, 215, 210],
        [
            15000,
            24000,
            36000,
            80000,
            177000,
            162000,
            301000,
            290000,
            361000,
            881000,
            1300000,
            2500000,
        ],
        strict=False,
    )
]
EXAMPLE += [{"Stress": 205.0, "Cycles": 1e7, "Status": "Runout"}]
# Synthetic comparison material; distinct stress levels, lives and scatter.
EXAMPLE_B = [
    {"Stress": s, "Cycles": n, "Status": "Failure"}
    for s, n in zip(
        [375, 350, 330, 320, 305, 290, 280, 270, 260, 250, 240, 230],
        [
            18000,
            35000,
            60000,
            105000,
            170000,
            250000,
            420000,
            650000,
            1050000,
            1800000,
            3200000,
            5500000,
        ],
        strict=False,
    )
]
EXAMPLE_B += [{"Stress": 220.0, "Cycles": 1e7, "Status": "Runout"}]
SETTINGS = {
    "unit": "MPa",
    "confidence": 95,
    "compare_enabled": False,
    "query_stress": 250.0,
    "query_cycles": 1e6,
    "stress_ratio": -1.0,
    "spectrum": [
        {"Stress": 300.0, "Cycles": 1000.0},
        {"Stress": 250.0, "Cycles": 10000.0},
        {"Stress": 210.0, "Cycles": 50000.0},
    ],
}
for p in ("a", "b"):
    SETTINGS.update(
        {
            p + "_name": "Material " + p.upper(),
            p + "_source": "Test data",
            p + "_model": MODELS[0],
            p + "_rows": deepcopy(EXAMPLE if p == "a" else EXAMPLE_B),
            p + "_reference_stress": 250.0 if p == "a" else 275.0,
            p + "_reference_cycles": 1e5,
            p + "_basquin_slope": -0.12,
            p + "_semilog_slope": -45.0,
            p + "_limit_enabled": False,
            p + "_endurance_limit": 180.0,
            p + "_load_factor": 1.0,
        }
    )
VIEW = {
    "selected": "Design A",
    "plot_view": "S–N curve",
    "show_points": True,
    "show_ci": True,
    "show_comparison": True,
}
NOTES = [
    "Stress inputs are amplitudes (half the stress range), in the shared unit. All tests, specified curves and loads must use the same stress ratio R = minimum / maximum stress and compatible material, temperature, surface and environment conditions. No mean-stress correction is applied.",
    "Test-data fits use ordinary least squares: log10(stress amplitude) versus log10(cycles) for Basquin, or stress amplitude versus log10(cycles) for the library semi-log convention. Inverted fitted curves give point life estimates, not failure percentiles.",
    "Runouts are plotted as lower bounds on observed life and excluded from regression. This is not a censored-likelihood fit. A supplied endurance limit is a modeling assumption, never inferred automatically from runouts.",
    "Confidence bands describe the fitted mean response in regression space (geometric mean stress for Basquin); they are pointwise and exclude new-specimen scatter. They are not reliability bounds or confidence intervals on inverted life estimates. Specified curves have no fitted uncertainty.",
    "Miner damage is D = sum(n / N). One spectrum is the complete entered list of cycle counts; 1 / D estimates repetitions to the conventional D = 1 threshold. The rule ignores load sequence, interactions and changing material behavior. It is not a probability of failure.",
    "At or below a supplied endurance limit, modeled damage is zero. No modeled damage does not establish infinite physical life. Fatigue life estimates do not check yielding, ultimate strength, crack growth or low-cycle plasticity.",
]


def number(value, label, positive=True):
    try:
        value = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"{label}: enter a number.") from None
    if not np.isfinite(value) or (positive and value <= 0):
        raise ValueError(
            f"{label}: enter a finite " + ("positive number." if positive else "number.")
        )
    return value


def data_frame(rows, spectrum=False):
    return pd.DataFrame(rows, columns=SPECTRUM_COLUMNS if spectrum else COLUMNS)


def validate_rows(rows, spectrum=False):
    frame = data_frame(rows, spectrum).dropna(how="all")
    if len(frame) > 10000:
        raise ValueError("Use at most 10,000 rows per table.")
    for col in ["Stress", "Cycles"]:
        values = pd.to_numeric(frame[col], errors="coerce").astype(float)
        if not np.isfinite(values).all() or (values <= 0).any():
            raise ValueError(f"{col}: every row needs a finite positive value.")
        frame[col] = values
    if not spectrum:
        frame["Status"] = frame.Status.map(lambda v: str(v).strip().title())
        if not frame.Status.isin(["Failure", "Runout"]).all():
            raise ValueError("Status must be Failure or Runout.")
    return frame.reset_index(drop=True)


def read_csv(text, spectrum=False):
    if len(text) > 5_000_000:
        raise ValueError("Use a table smaller than 5 MB.")
    try:
        frame = pd.read_csv(io.StringIO(text), sep=None, engine="python")
    except (ValueError, pd.errors.ParserError):
        raise ValueError("Could not read the table. Include column headers.") from None
    columns = SPECTRUM_COLUMNS if spectrum else COLUMNS
    if not set(columns) <= set(frame.columns):
        raise ValueError("Required columns: " + ", ".join(columns))
    return validate_rows(frame, spectrum)


def fit_curve(settings, prefix):
    def get(key):
        return settings[prefix + "_" + key]

    name = str(get("name")).strip() or "Material " + prefix.upper()
    model = get("model")
    source = get("source")
    if model not in MODELS or source not in ["Test data", "Specified curve"]:
        raise ValueError("Choose a supported curve and source.")
    loglog = model == MODELS[0]
    rows = []
    regression = None
    if source == "Test data":
        frame = validate_rows(get("rows"))
        rows = frame.to_dict("records")
        failed = frame[frame.Status == "Failure"]
        if len(failed) < 3:
            raise ValueError(name + ": enter at least three failures to fit a curve.")
        x = np.log10(failed.Cycles.to_numpy())
        y = np.log10(failed.Stress.to_numpy()) if loglog else failed.Stress.to_numpy()
        centre = float(x.mean())
        ss = float(np.sum((x - centre) ** 2))
        if ss < 1e-16:
            raise ValueError(name + ": failures must span at least two distinct cycle counts.")
        slope = float(np.sum((x - centre) * (y - y.mean())) / ss)
        level = float(y.mean())
        residual = y - (level + slope * (x - centre))
        regression = {"n": len(x), "ss": ss, "variance": float(np.sum(residual**2) / (len(x) - 2))}
        cycle_range = [float(failed.Cycles.min()), float(failed.Cycles.max())]
        stress_range = [float(failed.Stress.min()), float(failed.Stress.max())]
    else:
        ref = number(get("reference_stress"), "Reference stress")
        cycles = number(get("reference_cycles"), "Reference cycles")
        slope = number(get("basquin_slope" if loglog else "semilog_slope"), "Slope", False)
        centre = float(np.log10(cycles))
        level = float(np.log10(ref)) if loglog else ref
        cycle_range = [cycles / 100, cycles * 100]
        stress_range = None
    if not np.isfinite([slope, centre, level]).all() or slope >= -1e-12:
        raise ValueError(name + ": the S–N slope must be negative and distinguishable from zero.")
    limit = number(get("endurance_limit"), "Endurance limit") if get("limit_enabled") else None
    if (
        limit
        and source == "Test data"
        and any(r["Stress"] <= limit and r["Status"] == "Failure" for r in rows)
    ):
        raise ValueError(
            name + ": endurance limit conflicts with an observed failure at or below that stress."
        )
    if (
        limit
        and source == "Specified curve"
        and limit >= number(get("reference_stress"), "Reference stress")
    ):
        raise ValueError(name + ": endurance limit must be below the reference stress.")
    return {
        "name": name,
        "model": model,
        "source": source,
        "loglog": loglog,
        "centre": centre,
        "level": level,
        "slope": slope,
        "regression": regression,
        "cycle_range": cycle_range,
        "stress_range": stress_range,
        "limit": limit,
        "rows": rows,
        "load_factor": number(get("load_factor"), "Load multiplier"),
    }


def stress_at(curve, cycles):
    x = np.asarray(cycles, dtype=float)
    y = curve["level"] + curve["slope"] * (np.log10(x) - curve["centre"])
    with np.errstate(over="ignore", under="ignore"):
        y = 10.0**y if curve["loglog"] else y
    if curve["limit"] is not None:
        y = np.maximum(y, curve["limit"])
    if not np.isfinite(y).all() or np.any(y <= 0):
        raise ValueError(
            "Requested cycles exceed the positive, numerically supported stress range of this curve."
        )
    return y


def life_at(curve, stress):
    stress = number(stress, "Stress amplitude")
    if curve["limit"] is not None and stress <= curve["limit"]:
        return float("inf")
    y = np.log10(stress) if curve["loglog"] else stress
    exponent = curve["centre"] + (y - curve["level"]) / curve["slope"]
    if not -250 <= exponent <= 250:
        raise ValueError(
            "Requested stress gives a life outside the numerically supported range. Review the curve and load."
        )
    return float(10.0**exponent)


def fmt(value):
    return "No modeled fatigue failure" if value is None or np.isinf(value) else f"{value:,.6g}"


@dataclass
class FatigueResult:
    curves: list
    comparison: pd.DataFrame
    damage: pd.DataFrame
    notices: list
    confidence: float
    query_stress: float
    query_cycles: float
    stress_ratio: float
    unit: str
    spectrum: list
    workspace: str = "physics"


def calculate(settings):
    unit = str(settings["unit"]).strip()
    if unit not in ["MPa", "GPa", "Pa", "psi", "ksi"]:
        raise ValueError("Choose a supported stress unit.")
    confidence = number(settings["confidence"], "Confidence") / 100
    if not 0 < confidence < 1:
        raise ValueError("Confidence must be between 0 and 100%.")
    ratio = number(settings["stress_ratio"], "Stress ratio", False)
    if ratio >= 1:
        raise ValueError(
            "Stress ratio R must be less than 1 for the supported cyclic-loading convention."
        )
    query = number(settings["query_stress"], "Query stress")
    cycles = number(settings["query_cycles"], "Query cycles")
    spectrum = validate_rows(settings["spectrum"], True)
    if spectrum.empty:
        raise ValueError("Enter at least one load-spectrum row.")
    curves = []
    summary = []
    damage = []
    notices = []
    for p, label in [("a", "Design A")] + (
        [("b", "Design B")] if settings["compare_enabled"] else []
    ):
        curve = fit_curve(settings, p)
        curve["label"] = label
        curves.append(curve)
        amplitude = query * curve["load_factor"]
        life = life_at(curve, amplitude)
        target = float(stress_at(curve, cycles))
        total = 0.0
        out_of_range = False
        for i, row in spectrum.iterrows():
            applied = float(row.Stress) * curve["load_factor"]
            rated = life_at(curve, applied)
            d = float(row.Cycles) / rated
            if not np.isfinite(d):
                raise ValueError("Damage exceeds the numerical range. Review the load spectrum.")
            total += d
            outside = (
                curve["stress_range"] is not None
                and not curve["stress_range"][0] <= applied <= curve["stress_range"][1]
            )
            out_of_range |= outside
            damage.append(
                {
                    "Design": label,
                    "Block": i + 1,
                    "Applied stress": applied,
                    "Cycles": float(row.Cycles),
                    "Life N": None if np.isinf(rated) else rated,
                    "Damage n/N": d,
                    "Range": "No modeled damage"
                    if np.isinf(rated)
                    else "Extrapolated"
                    if outside
                    else "Within test range"
                    if curve["stress_range"]
                    else "Specified curve",
                }
            )
        count = float(spectrum.Cycles.sum())
        repetitions = 1 / total if total else float("inf")
        total_cycles = count / total if total else float("inf")
        if not np.isfinite(total) or (total and not np.isfinite([repetitions, total_cycles]).all()):
            raise ValueError("Spectrum life exceeds the numerical range.")
        summary.append(
            {
                "Design": label,
                "Material": curve["name"],
                "Query amplitude": amplitude,
                "Life at query (cycles)": fmt(life),
                "Stress at target cycles": target,
                "Damage / spectrum": total,
                "Spectrum repeats to D=1": fmt(repetitions),
                "Cycles to D=1": fmt(total_cycles),
            }
        )
        curve.update(
            query_life=None if np.isinf(life) else life,
            query_amplitude=amplitude,
            target_stress=target,
            damage=total,
            repetitions=None if np.isinf(repetitions) else repetitions,
            total_cycles=None if np.isinf(total_cycles) else total_cycles,
        )
        if curve["source"] == "Test data":
            if any(r["Status"] == "Runout" for r in curve["rows"]):
                notices.append(label + ": runouts are shown but excluded from the fitted curve.")
            if (
                out_of_range
                or not curve["stress_range"][0] <= amplitude <= curve["stress_range"][1]
                or not curve["cycle_range"][0] <= cycles <= curve["cycle_range"][1]
            ):
                notices.append(
                    label + ": at least one estimate extrapolates beyond the failure-test range."
                )
        if total >= 1:
            notices.append(
                label + ": one entered spectrum reaches or exceeds the D = 1 damage threshold."
            )
    return FatigueResult(
        curves,
        pd.DataFrame(summary),
        pd.DataFrame(damage),
        notices,
        confidence,
        query,
        cycles,
        ratio,
        unit,
        spectrum.to_dict("records"),
    )


def chart(
    result,
    selected="Design A",
    plot_view="S–N curve",
    show_points=True,
    show_ci=True,
    show_comparison=True,
):
    curves = (
        result.curves if show_comparison else [c for c in result.curves if c["label"] == selected]
    )
    figure = go.Figure()
    colors = ["#276b9a", "#be7539"]
    yvalues = []
    if plot_view == "Damage by block":
        for curve in curves:
            rows = result.damage[result.damage.Design == curve["label"]]
            figure.add_trace(
                go.Scatter(
                    x=rows.Block.to_numpy(),
                    y=rows["Damage n/N"].to_numpy(),
                    mode="lines+markers",
                    name=curve["label"] + " · " + curve["name"],
                    line_color=colors[result.curves.index(curve)],
                )
            )
        ymax = max(float(result.damage["Damage n/N"].max()) * 1.15, 1e-6)
        figure.update_layout(
            xaxis_title="Load-spectrum block",
            yaxis_title="Miner damage n/N",
            xaxis=dict(range=[0.7, len(result.spectrum) + 0.3], dtick=1),
            yaxis=dict(range=[0, ymax]),
        )
    else:
        low = min(c["cycle_range"][0] for c in curves)
        high = max(c["cycle_range"][1] for c in curves)
        for c in curves:
            for row in c["rows"]:
                low = min(low, row["Cycles"])
                high = max(high, row["Cycles"])
        low = min(low, result.query_cycles)
        high = max(high, result.query_cycles)
        xmin = max(-250.0, np.log10(low) - 0.15)
        xmax = min(250.0, np.log10(high) + 0.15)
        x = np.logspace(xmin, xmax, 350)
        for curve in curves:
            color = colors[result.curves.index(curve)]
            name = curve["label"] + " · " + curve["name"]
            transformed = curve["level"] + curve["slope"] * (np.log10(x) - curve["centre"])
            with np.errstate(over="ignore", under="ignore"):
                y = 10.0**transformed if curve["loglog"] else transformed
            valid = np.isfinite(y) & (
                (y > 0) if curve["limit"] is None else np.ones_like(y, dtype=bool)
            )
            xx = x[valid]
            yy = y[valid]
            if curve["limit"] is not None:
                yy = np.maximum(yy, curve["limit"])
            reg = curve["regression"]
            if show_ci and reg:
                width = t.ppf((1 + result.confidence) / 2, reg["n"] - 2) * np.sqrt(
                    reg["variance"]
                    * (1 / reg["n"] + (np.log10(xx) - curve["centre"]) ** 2 / reg["ss"])
                )
                lower = transformed[valid] - width
                upper = transformed[valid] + width
                with np.errstate(over="ignore", under="ignore"):
                    if curve["loglog"]:
                        lower = 10.0**lower
                        upper = 10.0**upper
                mask = np.isfinite(lower) & np.isfinite(upper) & (lower > 0)
                # Endurance plateaus are supplied assumptions, with no fitted CI.
                if curve["limit"] is not None:
                    mask &= lower > curve["limit"]
                figure.add_trace(
                    go.Scatter(
                        x=xx[mask], y=lower[mask], line_width=0, showlegend=False, hoverinfo="skip"
                    )
                )
                figure.add_trace(
                    go.Scatter(
                        x=xx[mask],
                        y=upper[mask],
                        line_width=0,
                        fill="tonexty",
                        fillcolor="rgba(39,107,154,0.13)"
                        if color == colors[0]
                        else "rgba(190,117,57,0.13)",
                        name=name + f" · {result.confidence:.0%} mean CI",
                    )
                )
                yvalues.extend(upper[mask])
                yvalues.extend(lower[mask])
            figure.add_trace(go.Scatter(x=xx, y=yy, mode="lines", line_color=color, name=name))
            yvalues.extend(yy)
            if show_points:
                frame = data_frame(curve["rows"])
                for status, symbol in [("Failure", "circle"), ("Runout", "triangle-right")]:
                    rows = frame[frame.Status == status]
                    if not rows.empty:
                        figure.add_trace(
                            go.Scatter(
                                x=rows.Cycles.to_numpy(),
                                y=rows.Stress.to_numpy(),
                                mode="markers",
                                marker=dict(color=color, symbol=symbol, size=8),
                                name=curve["label"] + " · " + status,
                            )
                        )
                        yvalues.extend(rows.Stress)
        ymax = max(yvalues) * 1.08 if yvalues else 1.0
        figure.update_layout(
            xaxis=dict(title="Cycles to failure N", type="log", range=[xmin, xmax]),
            yaxis=dict(title=f"Stress amplitude ({result.unit})", range=[0, ymax]),
        )
    figure.update_layout(
        template="plotly_white",
        height=450,
        margin=dict(l=10, r=15, t=25, b=10),
        legend=dict(orientation="h", y=-0.2),
    )
    return figure


def pack_result(result):
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{
            k: table(getattr(result, k))
            if k in {"comparison", "damage"}
            else deepcopy(getattr(result, k))
            for k in FatigueResult.__dataclass_fields__
        },
    }


def unpack_result(payload):
    from snapshots import restore_table

    return FatigueResult(
        **{
            k: restore_table(payload[k]) if k in {"comparison", "damage"} else deepcopy(payload[k])
            for k in FatigueResult.__dataclass_fields__
        }
    )


def report_sections(run):
    from reports import static_chart

    result = unpack_result(run["result"])
    summary = pd.DataFrame(
        [
            ["Method", "Stress-life fatigue / Miner damage"],
            ["Stress unit", result.unit],
            ["Stress ratio R", result.stress_ratio],
            ["Query amplitude", result.query_stress],
            ["Target cycles", result.query_cycles],
        ],
        columns=["Measure", "Value"],
    )
    comparison = result.comparison.melt(
        id_vars=["Design", "Material"], var_name="Measure", value_name="Value"
    ).drop(columns="Material")
    parameters = pd.DataFrame(
        [
            {
                "Design": c["label"],
                "Material": c["name"],
                "Curve": c["model"],
                "Source": c["source"],
                "Slope": c["slope"],
                "Reference cycles": 10 ** c["centre"],
                "Reference stress": 10 ** c["level"] if c["loglog"] else c["level"],
                "Endurance limit": c["limit"],
                "Load factor": c["load_factor"],
            }
            for c in result.curves
        ]
    )
    parameters = parameters.melt(id_vars="Design", var_name="Parameter", value_name="Value")
    tables = [
        ("Design comparison", comparison),
        ("Curve parameters", parameters),
        ("Load-spectrum damage", result.damage),
    ]
    return summary, static_chart(chart(result, **run["view"])), tables, result.notices + NOTES
