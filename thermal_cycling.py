"""Thermal-cycle acceleration with explicit cycle and elapsed-time ratios."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from mechanism_models import KB, MechanismResult, checked_exp
from strain_life import finite
from stress_units import TEMPERATURE_UNITS, convert_stress

MODELS = ["Thermal Coffin–Manson", "Norris–Landzberg"]
VIEWS = ["Cycle AF vs test temperature range", "Cycle AF vs test frequency"]
NOTES = [
    "Thermal Coffin-Manson: N = A (delta T)^(-n); AFcycles = Nuse/Ntest = (delta Ttest/delta Tuse)^n. This is a temperature-range acceleration law, distinct from the plastic-strain Coffin-Manson equation in Strain-life.",
    "Norris-Landzberg: N = A (delta T)^(-n) f^m exp[Ea/(k Tmax)]. AFcycles = (delta Ttest/delta Tuse)^n (fuse/ftest)^m exp[(Ea/k)(1/Tmax,use - 1/Tmax,test)]. m is positive in this convention. Temperatures in the exponential are absolute K; Ea is eV; k = 8.617333262145e-5 eV/K.",
    "All primary life/exposure values are cycles. Equivalent use cycles = test cycles times AFcycles; required test cycles = target use cycles divided by AFcycles. Optional projected use life = reference test life in cycles times AFcycles. No absolute life is inferred without a reference life. Cycle counts are continuous model estimates; round required counts upward when planning whole test cycles.",
    "Frequency is full cycles/hour. Elapsed-time AF = AFcycles times ftest/fuse. Equivalent use hours = equivalent use cycles/fuse; required test hours = required test cycles/ftest. These conversions assume continuous repetition of the specified cycle; calendar life with idle periods is not inferred. Coffin-Manson ignores frequency in cycle life, but frequency still affects elapsed time.",
    "Range sweeps hold each design’s test minimum temperature fixed and change its maximum. Norris-Landzberg therefore includes the resulting maximum-temperature effect. Frequency sweeps hold all temperatures fixed. Markers show the entered test condition, not measured data.",
    "Inputs are specified coefficients and repeated thermal cycles. Defaults are illustrative, not universal alloy properties or qualification criteria. Same failure mechanism, construction and compatible ramp/dwell conditions are assumed. The frequency term does not independently model dwell, ramp shape, creep, shock or phase changes. There are no fitted confidence intervals or failure probabilities.",
    "Norris-Landzberg convention: Texas Instruments, Board Level Reliability Primer for Embedded Processors, SPRABY2 (2015), section 4.2; https://www.ti.com/lit/an/spraby2/spraby2.pdf. Thermal fatigue models: NIST Engineering Statistics Handbook 8.1.5.3. Thermal coefficient fitting is not included. Mission profiles add a separate linear-damage assumption.",
]


def conditions(s, prefix):
    if s["thermal_temp_unit"] not in TEMPERATURE_UNITS:
        raise ValueError("Choose a supported thermal temperature unit.")
    out = {}
    for side in ["use", "test"]:
        lo, hi = [
            finite(
                s[prefix + "_thermal_" + side + "_" + end],
                side.title() + " " + end + " temperature",
                -1e6,
                1e6,
            )
            for end in ["min", "max"]
        ]
        k = convert_stress([lo, hi], s["thermal_temp_unit"], "K")
        if k[0] <= 0 or k[1] <= 0:
            raise ValueError("Temperatures must be above absolute zero.")
        if k[1] <= k[0]:
            raise ValueError(side.title() + " maximum temperature must exceed its minimum.")
        out.update(
            {
                side + "_min": lo,
                side + "_max": hi,
                side + "_min_k": float(k[0]),
                side + "_max_k": float(k[1]),
                side + "_range_k": float(k[1] - k[0]),
                side + "_frequency": finite(
                    s[prefix + "_thermal_" + side + "_frequency"],
                    side.title() + " cycling frequency",
                    1e-9,
                    1e9,
                ),
            }
        )
    code = "cm" if s["mechanism"] == MODELS[0] else "nl"
    from thermal_fitting import active_fit

    fitted = active_fit(s, prefix)
    if fitted is not None:
        out.update(fitted["coefficients"])
        return out
    out["n"] = finite(s[prefix + "_thermal_n_" + code], "Temperature-range exponent n", 0.0, 20.0)
    out["m"] = (
        finite(s[prefix + "_thermal_m"], "Frequency exponent m", 0.0, 5.0) if code == "nl" else 0.0
    )
    out["ea"] = (
        finite(s[prefix + "_thermal_ea"], "Activation energy", 0.0, 10.0) if code == "nl" else 0.0
    )
    return out


def log_af(p, test_range=None, test_frequency=None):
    delta = p["test_range_k"] if test_range is None else np.asarray(test_range)
    frequency = p["test_frequency"] if test_frequency is None else np.asarray(test_frequency)
    maximum = p["test_min_k"] + delta
    return (
        p["n"] * np.log(delta / p["use_range_k"])
        + p["m"] * np.log(p["use_frequency"] / frequency)
        + p["ea"] / KB * (1 / p["use_max_k"] - 1 / maximum)
    )


def calculate(s):
    exposure = finite(s["thermal_test_cycles"], "Test cycles", 0.0, 1e15)
    target = finite(s["thermal_target_cycles"], "Target use cycles", 0.0, 1e15)
    designs = []
    rows = []
    inputs = []
    notices = []
    for prefix, label in [("a", "Design A")] + (
        [("b", "Design B")] if s["compare_enabled"] else []
    ):
        try:
            p = conditions(s, prefix)
            logratio = float(log_af(p))
            af = checked_exp(logratio, "Cycle acceleration factor")
            equivalent = (
                checked_exp(np.log(exposure) + logratio, "Equivalent use cycles")
                if exposure
                else 0.0
            )
            required = (
                checked_exp(np.log(target) - logratio, "Required test cycles") if target else 0.0
            )
            from thermal_fitting import active_fit, extrapolates, prediction, predictions

            fitted = active_fit(s, prefix)
            reference = (
                finite(s[prefix + "_thermal_reference_cycles"], "Reference test life", 1e-12, 1e15)
                if s["thermal_reference_enabled"] and fitted is None
                else None
            )
            if fitted is not None:
                reference = prediction(
                    fitted, p["test_min_k"], p["test_max_k"], p["test_frequency"]
                )[0]
            projected = (
                checked_exp(np.log(reference) + logratio, "Projected use cycles")
                if reference is not None
                else None
            )
            time_af = checked_exp(
                logratio + np.log(p["test_frequency"] / p["use_frequency"]),
                "Elapsed-time acceleration factor",
            )
            use_hours = (
                checked_exp(np.log(equivalent) - np.log(p["use_frequency"]), "Equivalent use hours")
                if equivalent
                else 0.0
            )
            test_hours = (
                checked_exp(np.log(required) - np.log(p["test_frequency"]), "Required test hours")
                if required
                else 0.0
            )
            projected_hours = (
                checked_exp(np.log(projected) - np.log(p["use_frequency"]), "Projected use hours")
                if projected is not None
                else None
            )
        except ValueError as exc:
            raise ValueError(label + ": " + str(exc)) from None
        name = str(s[prefix + "_name"]).strip() or label
        designs.append(
            {
                "label": label,
                "name": name,
                "conditions": p,
                "af": af,
                "equivalent": equivalent,
                "required": required,
                "reference": reference,
                "projected": projected,
                "time_af": time_af,
                "use_hours": use_hours,
                "test_hours": test_hours,
                "projected_hours": projected_hours,
            }
        )
        if fitted is not None:
            designs[-1]["fit"] = fitted
            designs[-1]["predictions"] = predictions(fitted, p)
            notices.extend(label + ": " + msg for msg in fitted["notices"])
            if extrapolates(fitted, p):
                notices.append(
                    label
                    + ": use conditions are outside the tested predictor region; life is extrapolated."
                )
        rows.append(
            {
                "Design": label,
                "Name": name,
                "Cycle acceleration factor": af,
                "Equivalent use cycles": equivalent,
                "Required test cycles": required,
                "Elapsed-time acceleration factor": time_af,
                "Equivalent use hours": use_hours,
                "Required test hours": test_hours,
                **(
                    {
                        "Projected use life (cycles)": projected,
                        "Projected use life (hours)": projected_hours,
                    }
                    if reference is not None
                    else {}
                ),
            }
        )
        pairs = [("Temperature-range exponent n", p["n"])]
        if s["mechanism"] == MODELS[1]:
            pairs.extend([("Frequency exponent m", p["m"]), ("Activation energy (eV)", p["ea"])])
        for side in ["use", "test"]:
            pairs.extend(
                [
                    (side.title() + " minimum (" + s["thermal_temp_unit"] + ")", p[side + "_min"]),
                    (side.title() + " maximum (" + s["thermal_temp_unit"] + ")", p[side + "_max"]),
                    (side.title() + " range (K)", p[side + "_range_k"]),
                    (side.title() + " frequency (cycles/hour)", p[side + "_frequency"]),
                ]
            )
        if reference is not None:
            pairs.append(("Reference test life (cycles)", reference))
        inputs.extend({"Design": label, "Input": key, "Value": value} for key, value in pairs)
        if af < 1:
            notices.append(
                label + ": cycle AF < 1; the test causes less predicted damage per cycle than use."
            )
    return MechanismResult(
        designs,
        pd.DataFrame(rows),
        pd.DataFrame(inputs),
        notices,
        s["mechanism"],
        "cycles",
        s["thermal_temp_unit"],
        s["density_unit"],
        exposure,
        target,
    )


def chart(
    r,
    selected="Design A",
    show_comparison=True,
    thermal_plot_view=VIEWS[0],
    show_ci=True,
    **_ignored,
):
    designs = r.designs if show_comparison else [d for d in r.designs if d["label"] == selected]
    sweep_frequency = thermal_plot_view == VIEWS[1]
    fig = go.Figure()
    ys = []
    xs = []
    colors = {"Design A": "#276b9a", "Design B": "#be7539"}
    for d in designs:
        p = d["conditions"]
        if sweep_frequency:
            x = np.geomspace(
                min(p["use_frequency"], p["test_frequency"]) / 3,
                max(p["use_frequency"], p["test_frequency"]) * 3,
                301,
            )
            logs = log_af(p, test_frequency=x)
            point = p["test_frequency"]
        else:
            delta = np.linspace(
                min(p["use_range_k"], p["test_range_k"]) * 0.5,
                max(p["use_range_k"], p["test_range_k"]) * 1.5,
                301,
            )
            # Differences have a scale factor but no Celsius/Fahrenheit offset.
            factor = 1.8 if r.temp_unit == "°F" else 1.0
            x = delta * factor
            logs = log_af(p, test_range=delta)
            point = p["test_range_k"] * factor
        valid = np.isfinite(logs) & (np.abs(logs) < np.log(1e300))
        y = np.exp(logs[valid])
        xs.extend(x[valid])
        ys.extend(y)
        ys.append(d["af"])
        xs.append(point)
        if show_ci and d.get("fit") and d["fit"]["covariance"] is not None:
            from thermal_fitting import design_vector, interval

            f = d["fit"]
            zu = design_vector(f, p["use_min_k"], p["use_max_k"], p["use_frequency"])
            minima = np.full(len(x), p["test_min_k"])
            maxima = np.full(len(x), p["test_max_k"]) if sweep_frequency else minima + delta
            freq = x if sweep_frequency else np.full(len(x), p["test_frequency"])
            zt = design_vector(f, minima, maxima, freq)
            g = np.column_stack([zu - zt, np.zeros(len(x))])
            lo, hi = interval(f, logs, g)
            mask = valid & np.isfinite(lo) & np.isfinite(hi)
            if mask.any():
                fig.add_trace(
                    go.Scatter(
                        x=x[mask], y=lo[mask], mode="lines", line=dict(width=0), showlegend=False
                    )
                )
                fig.add_trace(
                    go.Scatter(
                        x=x[mask],
                        y=hi[mask],
                        mode="lines",
                        line=dict(width=0),
                        fill="tonexty",
                        fillcolor="rgba(39,107,154,0.15)"
                        if d["label"] == "Design A"
                        else "rgba(190,117,57,0.15)",
                        name=d["label"] + " fitted CI",
                    )
                )
                ys.extend(lo[mask])
                ys.extend(hi[mask])
        fig.add_trace(
            go.Scatter(
                x=np.asarray(x[valid]),
                y=y,
                mode="lines",
                name=d["label"] + " · " + d["name"],
                line_color=colors[d["label"]],
            )
        )
        fig.add_trace(
            go.Scatter(
                x=np.array([point]),
                y=np.array([d["af"]]),
                mode="markers",
                name=d["label"] + " · Entered test",
                showlegend=False,
                marker=dict(color=colors[d["label"]], symbol="diamond", size=9),
            )
        )
    xr = [np.log10(min(xs)), np.log10(max(xs))] if sweep_frequency else [0, max(xs)]
    fig.update_layout(
        template="plotly_white",
        height=470,
        margin=dict(l=10, r=15, t=20, b=10),
        legend=dict(orientation="h", y=-0.22),
        xaxis=dict(
            title="Test frequency (cycles/hour)"
            if sweep_frequency
            else "Test temperature range ΔT (" + r.temp_unit + ")",
            type="log" if sweep_frequency else "linear",
            range=xr,
        ),
        yaxis=dict(
            title="Cycle AF · N(use) / N(test)",
            type="log",
            range=[np.log10(min(ys)) - 0.1, np.log10(max(ys)) + 0.1],
        ),
    )
    return fig
