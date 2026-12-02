"""Reusable mission assets and predictions from immutable saved model snapshots.

Variable-stress lifetime prediction uses cumulative exposure, not a product of
fresh-unit block survivals. See docs/MISSION_PROFILES.md for the model contract.
"""

import math
from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.stats import norm

from stress_units import convert_stress, infer_type

SETTINGS = {
    "unit": "hours",
    "confidence": 95.0,
    "mission_source": None,
    "profile": None,
    "repetitions": 1.0,
}
VIEW = {"selected": "Mission prediction", "show_ci": True}
HOURS = {
    "hours": 1.0,
    "days": 24.0,
    "months": 365.25 * 24 / 12,
    "years": 365.25 * 24,
    "minutes": 1 / 60,
    "seconds": 1 / 3600,
}
NOTES = [
    "Blocks run in row order. Fractional repetitions end partway through the next chronological pass. Duty is the fraction operating within a block; aging pauses during the remaining time. Storage aging and transition damage are not included.",
    "Lifetime predictions start with new units. Accelerated predictions assume cumulative exposure and an unchanged failure mechanism and distribution shape across conditions. A constant-stress fit does not by itself validate this varying-stress assumption.",
    "Confidence bands, where available, are pointwise parameter-confidence bounds. They exclude uncertainty in the future profile, model selection, and the cumulative-exposure assumption.",
    "Repairable results are expected cumulative failure counts per system from operating age zero, not survival probability or availability. The model is assumed to apply on the operating-time clock; no temperature/load acceleration or repair downtime model is inferred.",
    "Deterministic physics results retain their reference endpoint and show linear damage or equivalent exposure, never a failure probability. Thermal cycles use frequency to map elapsed operating time to cycles.",
]
REFERENCES = [
    "https://help.reliasoft.com/reference/accelerated_life_testing_data_analysis/alt/time-varying_stress_models.html",
    "https://www.itl.nist.gov/div898/handbook/apr/section1/apr14.htm",
]


def number(value, label, low=0.0, high=1e15):
    try:
        v = float(value)
    except (ValueError, TypeError):
        raise ValueError(label + " must be numeric.") from None
    if isinstance(value, bool) or not math.isfinite(v) or not low <= v <= high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}.")
    return v


def time_factor(origin, target):
    if origin == target:
        return 1.0
    if origin in HOURS and target in HOURS:
        return HOURS[origin] / HOURS[target]
    raise ValueError(f"Cannot convert {origin} to {target}. Use a compatible profile unit.")


def source_from_run(run, model=None):
    from result_records import evidence_record

    payload = run["result"]
    kind = payload.get("workspace", "life")
    if kind in {"life", "alt"}:
        if model not in payload.get("fits", {}):
            raise ValueError("Choose a saved fitted model.")
        if kind == "alt" and model.split(" / ")[0] not in {"Weibull", "Lognormal", "Exponential"}:
            raise ValueError(
                "Varying-stress ALT supports Weibull, Lognormal, and Exponential scale families."
            )
        if kind == "life":
            from models import MODEL_SPECS

            if (
                MODEL_SPECS[model].family in {"Normal", "Gumbel", "Beta"}
                or MODEL_SPECS[model].adjustment
            ):
                raise ValueError("Use a positive-lifetime model without a zero-time subpopulation.")
    elif kind == "repairable":
        if not payload.get("model"):
            raise ValueError("Run a repairable power-law fit first.")
        model = payload["model"].get(
            "method", run["settings"].get("growth_method", "Power-law process")
        )
    elif kind == "physics_mechanism":
        if model not in [d["label"] for d in payload["designs"]]:
            raise ValueError("Choose a saved design.")
    else:
        raise ValueError("This model does not support mission prediction.")
    value = deepcopy(payload)
    if kind in {"life", "alt"}:
        value["fits"] = {model: value["fits"][model]}
    return {
        "run_id": run["id"],
        **evidence_record(run),
        "build_provenance": deepcopy(payload.get("build_provenance", {"status": "Unspecified"})),
        "analysis_id": run["analysis_id"],
        "dataset_id": run.get("dataset_id"),
        "analysis_name": run["analysis_name"],
        "saved_at": run["created_at"],
        "kind": kind,
        "model": model,
        "unit": run["settings"]["unit"],
        "settings": deepcopy(run["settings"]),
        "view": deepcopy(run["view"]),
        "payload": value,
        "data_hash": run.get("data_hash"),
        "tested_stresses": [
            {k: row[k] for k in ("Stress", "Stress2") if k in row} for row in run.get("data", [])
        ]
        if kind == "alt"
        else [],
    }


def source_key(source):
    return source["run_id"] + " / " + source["model"]


def channel_label(channel):
    return channel["name"] + " (" + (channel.get("custom_unit") or channel["unit"]) + ")"


def catalog(runs):
    sources = {}
    seen = set()
    from source_tracking import latest_runs

    runs = latest_runs(runs)
    for run in sorted(runs, key=lambda r: r["created_at"], reverse=True):
        p = run["result"]
        kind = p.get("workspace", "life")
        names = (
            list(p.get("fits", {}))
            if kind in {"life", "alt"}
            else [d["label"] for d in p.get("designs", [])]
            if kind == "physics_mechanism"
            else [None]
            if kind == "repairable"
            else []
        )
        for name in names:
            identity = (run["analysis_id"], kind, name)
            if identity in seen:
                continue
            seen.add(identity)
            try:
                source = source_from_run(run, name)
                sources[source_key(source)] = source
            except (ValueError, KeyError):
                continue
    return sources


def channels(source):
    """Physical channel roles allow compatible profiles to cross workspaces."""
    if not source or source["kind"] in {"life", "repairable"}:
        return []
    s = source["settings"]
    if source["kind"] == "alt":
        result = []
        for suffix in ("", "2"):
            if "stress_unit" + suffix not in s:
                continue
            unit = s["stress_unit" + suffix]
            result.append(
                {
                    "type": s.get("stress_type" + suffix, infer_type(unit)),
                    "unit": unit,
                    "name": s.get("stress_name" + suffix, "Stress" + suffix),
                    "role": "stress" + suffix,
                    "custom_unit": s.get("stress_custom_unit" + suffix, "").strip(),
                }
            )
        return result
    from mission_profiles import context

    c = context(s)
    if c["thermal"]:
        return [
            {"type": "Temperature", "unit": c["temp_unit"], "name": "Minimum", "role": "minimum"},
            {"type": "Temperature", "unit": c["temp_unit"], "name": "Maximum", "role": "maximum"},
            {"type": "Frequency", "unit": "cycles/hour", "name": "Frequency", "role": "frequency"},
        ]
    result = [
        {"type": "Temperature", "unit": c["temp_unit"], "name": "Temperature", "role": "stress"}
    ]
    if c["kind"]:
        result.append(
            {
                "type": c["kind"],
                "unit": c["stress_unit"],
                "name": c["name"],
                "role": "stress2",
                "custom_unit": s.get("eyring_custom_unit", "").strip()
                if c["kind"] == "Custom"
                else "",
            }
        )
    return result


def new_profile(source=None, name="Mission profile"):
    from projects import identifier

    cs = channels(source)
    unit = source["unit"] if source else "hours"
    if any(c["role"] == "frequency" for c in cs):
        unit = "hours"
    rows = [{"Block": "Operating", "Duration": 100.0, "Duty": 1.0}]
    if source and source["kind"] == "alt":
        for i, _c in enumerate(cs):
            rows[0]["Stress" + str(i + 1)] = source["view"].get(
                "use_stress" + ("2" if i else ""), 25.0
            )
    elif source and source["kind"] == "physics_mechanism":
        from mission_profiles import context, display_frame, get_rows

        c = context(source["settings"])
        prefix = "a" if source["model"] == "Design A" else "b"
        legacy = display_frame(source["settings"], get_rows(source["settings"], prefix)).to_dict(
            orient="records"
        )
        rows = []
        for r in legacy:
            row = {
                "Block": r["Block"],
                "Duration": r["Exposure"] / r["Frequency"]
                if c["thermal"] and r["Frequency"] > 0
                else r["Exposure"],
                "Duty": 1.0,
            }
            keys = (
                ["Minimum", "Maximum", "Frequency"]
                if c["thermal"]
                else ["Temperature"] + (["Stress"] if c["kind"] else [])
            )
            for i, k in enumerate(keys):
                row["Stress" + str(i + 1)] = r[k]
            rows.append(row)
    return {
        "id": identifier(),
        "revision": 1,
        "name": name,
        "unit": unit,
        "channels": cs,
        "rows": rows,
    }


def mapped_rows(profile, source):
    rows = deepcopy(profile["rows"])
    required = channels(source)
    provided = profile.get("channels", [])
    if required:
        used = set()
        mapping = []
        for need in required:
            choices = [
                i for i, c in enumerate(provided) if i not in used and c["type"] == need["type"]
            ]
            exact = [i for i in choices if provided[i].get("role") == need["role"]]
            if exact:
                choices = exact
            if len(choices) != 1:
                raise ValueError(
                    "Profile needs an unambiguous "
                    + need["name"]
                    + " channel. Create a compatible profile or choose another model."
                )
            idx = choices[0]
            used.add(idx)
            mapping.append(idx)
            if need["type"] == "Custom" and (
                provided[idx]["unit"] != need["unit"]
                or provided[idx]["name"] != need["name"]
                or provided[idx].get("custom_unit", "") != need.get("custom_unit", "")
            ):
                raise ValueError("Custom stress names and units must match the model.")
        for row in rows:
            converted = {}
            for i, idx in enumerate(mapping):
                v = number(row.get("Stress" + str(idx + 1)), required[i]["name"], -1e6, 1e15)
                if required[i]["type"] == "Frequency":
                    v = number(v, "Frequency", 1e-9, 1e9)
                else:
                    v = float(convert_stress(v, provided[idx]["unit"], required[i]["unit"]))
                    kind = required[i]["type"]
                    unit = required[i]["unit"]
                    if kind == "Temperature" and float(convert_stress(v, unit, "K")) <= 0:
                        raise ValueError("Temperatures must be above absolute zero.")
                    if (
                        kind == "Humidity"
                        and not 0 < float(convert_stress(v, unit, "RH fraction")) <= 1
                    ):
                        raise ValueError("Humidity must be greater than 0 and at most 100% RH.")
                    if kind not in {"Temperature", "Humidity"} and v <= 0:
                        raise ValueError(required[i]["name"] + " must be greater than zero.")
                converted["Stress" + str(i + 1)] = v
            row.update(converted)
    return rows


def schedule(profile, repetitions):
    reps = number(repetitions, "Repetitions", 1e-9, 1000.0)
    raw = profile["rows"]
    if not raw or len(raw) > 500:
        raise ValueError("Enter between 1 and 500 profile blocks.")
    lengths = [
        number(r.get("Duration"), f"Block {i + 1} duration", 1e-12) for i, r in enumerate(raw)
    ]
    duties = [
        number(r.get("Duty", 1.0), f"Block {i + 1} duty", 0.0, 1.0) for i, r in enumerate(raw)
    ]
    horizon = math.fsum(lengths) * reps
    if horizon > 1e15 or math.ceil(reps) * len(raw) > 10000:
        raise ValueError(
            "Reduce repetitions: use at most 10,000 scheduled blocks and 1e15 elapsed units."
        )
    output = []
    elapsed = 0.0
    for repeat in range(math.ceil(reps)):
        for index, row in enumerate(raw):
            remaining = horizon - elapsed
            if remaining <= 0 or (output and remaining <= horizon * 1e-14):
                return output
            duration = min(lengths[index], remaining)
            output.append(
                {
                    **deepcopy(row),
                    "Block": str(row.get("Block") or f"Block {index + 1}")[:100],
                    "Duration": duration,
                    "Duty": duties[index],
                    "Start": elapsed,
                    "End": elapsed + duration,
                    "Repeat": repeat + 1,
                    "Index": index,
                }
            )
            elapsed += duration
    return output


def _weibull_bands(z, beta, grad_logz, cov, beta_index, log_beta, confidence):
    h = np.exp(np.clip(beta * np.log(np.maximum(z, 1e-300)), -745, 700))
    h[z == 0] = 0.0
    survival = np.exp(-h)
    if cov is None:
        return survival, None, None
    g = beta * grad_logz
    g[:, beta_index] += np.log(np.maximum(z, 1e-300)) * (beta if log_beta else 1.0)
    spread = norm.ppf((1 + confidence) / 2) * np.sqrt(
        np.maximum(np.einsum("ij,jk,ik->i", g, cov, g), 0)
    )
    q = beta * np.log(np.maximum(z, 1e-300))
    lo = np.exp(-np.exp(np.clip(q + spread, -745, 700)))
    hi = np.exp(-np.exp(np.clip(q - spread, -745, 700)))
    lo[z == 0] = hi[z == 0] = 1.0
    return survival, lo, hi


def _accumulate(grid, durations, rates):
    # Each row is a point within one scheduled block, including exact boundaries.
    ends = np.cumsum(durations)
    starts = np.r_[0.0, ends[:-1]]
    ages = np.r_[0.0, np.cumsum(np.asarray(durations) * rates)[:-1]]
    idx = np.minimum(np.searchsorted(ends, grid, side="right"), len(ends) - 1)
    return ages[idx] + (grid - starts[idx]) * rates[idx], idx


@dataclass
class MissionResult:
    source: dict
    profile: dict
    repetitions: float
    unit: str
    metric: str
    timeline: pd.DataFrame
    blocks: pd.DataFrame
    comparison: pd.DataFrame
    notices: list
    confidence: float
    workspace: str = "mission"


def calculate(settings):
    source = settings.get("mission_source")
    profile = settings.get("profile")
    if not profile:
        raise ValueError("Create or select a mission profile.")
    if not source:
        raise ValueError("Select a saved model to predict this mission.")
    profile = deepcopy(profile)
    mapped = {**profile, "rows": mapped_rows(profile, source)}
    blocks = schedule(mapped, settings["repetitions"])
    durations = np.array([r["Duration"] for r in blocks])
    duties = np.array([r["Duty"] for r in blocks])
    ends = np.cumsum(durations)
    # Resolve steps exactly and use a bounded regular grid to show the full horizon.
    grid = np.unique(np.r_[0.0, ends, np.linspace(0.0, ends[-1], 600)])
    exposure, idx = _accumulate(grid, durations, duties)
    from snapshots import unpack

    fitted = unpack(source["payload"])
    kind = source["kind"]
    confidence = settings["confidence"] / 100
    if not 0 < confidence < 1:
        raise ValueError("Confidence must be between 0 and 100%.")
    notices = []
    low = high = None
    metric = "Reliability"
    equivalent = exposure.copy()
    parameters = None
    if kind == "life":
        dist = fitted.fits[source["model"]].distribution
        equivalent = exposure * time_factor(profile["unit"], source["unit"])
        from analysis import distribution_values, fitted_survival_bounds

        values = np.asarray(distribution_values(dist, equivalent), dtype=float)
        from models import MODEL_SPECS

        if MODEL_SPECS[source["model"]].curve_ci:
            low, high = fitted_survival_bounds(dist, equivalent, confidence)
        notices.append(
            "Life Data uses operating age only; environmental channels do not change this model."
        )
    elif kind in {"alt", "physics_mechanism"}:
        cs = channels(source)
        stress = np.array([[row["Stress" + str(i + 1)] for i in range(len(cs))] for row in blocks])
        if kind == "alt":
            from alt import outside_test_region, stress_values

            stress = np.column_stack(
                [stress_values(stress[:, i], c["unit"]) for i, c in enumerate(cs)]
            )
            model = fitted.fits[source["model"]]
            loglife, gradients = model.loglife(stress if len(cs) > 1 else stress[:, 0])
            rates = duties * time_factor(profile["unit"], source["unit"]) * np.exp(-loglife)
            covariance = model.covariance
            family = model.family
            beta = model.parameters.get("beta", 1.0)
            beta_index = list(model.parameters).index("beta") if family == "Weibull" else -1
            log_beta = False
            if source.get("tested_stresses"):
                data = pd.DataFrame(source["tested_stresses"])
                unique_stresses = np.unique(
                    [[r["Stress" + str(i + 1)] for i in range(len(cs))] for r in blocks], axis=0
                )
                if any(
                    outside_test_region(
                        data, {"use_stress": r[0], **({"use_stress2": r[1]} if len(cs) > 1 else {})}
                    )
                    for r in unique_stresses
                ):
                    notices.append(
                        "One or more profile conditions are outside the saved test region; predictions extrapolate."
                    )
        else:
            from mission_profiles import block_log_af, context

            c = context(source["settings"])
            design = next(d for d in fitted.designs if d["label"] == source["model"])
            f = design.get("fit")
            family = "Weibull"
            log_beta = True
            if c["thermal"]:
                lo = convert_stress(stress[:, 0], cs[0]["unit"], "K")
                hi = convert_stress(stress[:, 1], cs[1]["unit"], "K")
                freq = stress[:, 2]
                if np.any(lo <= 0) or np.any(hi <= lo):
                    raise ValueError(
                        "Thermal maximum must exceed minimum, both above absolute zero."
                    )
                factor = time_factor(profile["unit"], "hours") * freq
                if f:
                    from thermal_fitting import design_vector

                    z = design_vector(f, lo, hi, freq)
                    from thermal_fitting import extrapolates

                    extrapolated = any(
                        extrapolates(
                            f, {"use_min_k": r[0], "use_max_k": r[1], "use_frequency": r[2]}
                        )
                        for r in np.unique(np.column_stack([lo, hi, freq]), axis=0)
                    )
            else:
                kelvin = convert_stress(stress[:, 0], cs[0]["unit"], "K")
                if np.any(kelvin <= 0):
                    raise ValueError("Temperatures must be above absolute zero.")
                factor = time_factor(profile["unit"], "hours" if f else source["unit"])
                if f:
                    from mechanism_fitting import design_vector

                    secondary = (
                        convert_stress(stress[:, 1], cs[1]["unit"], f["spec"]["canonical"])
                        if len(cs) > 1
                        else np.ones(len(stress))
                    )
                    z = design_vector(f, kelvin, secondary)
                    from mechanism_fitting import extrapolates

                    extrapolated = any(
                        extrapolates(
                            f,
                            {"use_k": r[0], "use_stress": r[1], "raw_unit": f["spec"]["canonical"]},
                        )
                        for r in np.unique(np.column_stack([kelvin, secondary]), axis=0)
                    )
            if f:
                if extrapolated:
                    notices.append(
                        "One or more profile conditions are outside the saved test region; predictions extrapolate."
                    )
                theta = np.asarray(f["theta"])
                loglife = z @ theta[:-1]
                gradients = np.column_stack([z, np.zeros(len(z))])
                beta = f["beta"]
                beta_index = len(theta) - 1
                covariance = None if f["covariance"] is None else np.asarray(f["covariance"])
                rates = duties * factor * np.exp(-loglife)
                notices.append(
                    "Mission survival uses the saved common-shape Weibull fit; it does not refit profile blocks."
                )
            else:
                af = []
                for i, _row in enumerate(blocks):
                    physical = (
                        {"Minimum": lo[i], "Maximum": hi[i], "Frequency": freq[i]}
                        if c["thermal"]
                        else {"Temperature": kelvin[i]}
                    )
                    if c["kind"]:
                        physical["Stress"] = float(
                            convert_stress(stress[i, 1], cs[1]["unit"], c["canonical"])
                        )
                    af.append(
                        math.exp(block_log_af(source["settings"], design["conditions"], physical))
                    )
                rates = duties * factor * np.array(af)
                projected = design["projected"]
                metric = "Cumulative damage" if projected is not None else "Equivalent exposure"
                if projected is not None:
                    rates /= projected
                values, _ = _accumulate(grid, durations, rates)
                equivalent = values.copy()
                parameters = "deterministic"
                notices.append(
                    "Deterministic reference endpoint: damage is not a failure probability."
                    if projected is not None
                    else "No reference life supplied; only equivalent exposure is available."
                )
        if parameters != "deterministic":
            if not np.isfinite(rates).all() or np.any(rates < 0):
                raise ValueError("Profile acceleration is outside the supported numerical range.")
            equivalent, _ = _accumulate(grid, durations, rates)
            if family == "Exponential":
                values = np.exp(-equivalent)
            # Full gradients include how every block's acceleration changes with the fit.
            accum_grad = np.column_stack(
                [
                    _accumulate(grid, durations, -rates * gradients[:, j])[0]
                    for j in range(gradients.shape[1])
                ]
            )
            grad_log = np.divide(
                accum_grad,
                equivalent[:, None],
                out=np.zeros_like(accum_grad),
                where=equivalent[:, None] > 0,
            )
            if family == "Weibull":
                values, low, high = _weibull_bands(
                    equivalent, beta, grad_log, covariance, beta_index, log_beta, confidence
                )
            elif family == "Lognormal":
                sigma = model.parameters["sigma"]
                w = np.log(np.maximum(equivalent, 1e-300)) / sigma
                values = norm.sf(w)
                values[equivalent == 0] = 1.0
                g = grad_log / sigma
                g[:, list(model.parameters).index("sigma")] -= w / sigma
                if covariance is not None:
                    width = norm.ppf((1 + confidence) / 2) * np.sqrt(
                        np.maximum(np.einsum("ij,jk,ik->i", g, covariance, g), 0)
                    )
                    low, high = norm.sf(w + width), norm.sf(w - width)
                    low[equivalent == 0] = high[equivalent == 0] = 1.0
            elif covariance is not None:
                width = norm.ppf((1 + confidence) / 2) * np.sqrt(
                    np.maximum(np.einsum("ij,jk,ik->i", grad_log, covariance, grad_log), 0)
                )
                logz = np.log(np.maximum(equivalent, 1e-300))
                low, high = (
                    np.exp(-np.exp(np.clip(logz + width, -745, 700))),
                    np.exp(-np.exp(np.clip(logz - width, -745, 700))),
                )
    elif kind == "repairable":
        from repairable import predictions

        equivalent = exposure * time_factor(profile["unit"], source["unit"])
        values, low, high = predictions(fitted.model, np.maximum(equivalent, 1e-300), confidence)
        values[equivalent == 0] = 0.0
        low[equivalent == 0] = high[equivalent == 0] = 0.0
        metric = "Expected cumulative failures"
        notices.append(
            "Per-system expected failures on an operating-time clock; environmental channels are not modeled."
        )
    else:
        raise ValueError("Unsupported mission model.")
    if not np.isfinite(values).all():
        raise ValueError("Mission prediction is outside the supported numerical range.")
    timeline = pd.DataFrame(
        {
            "Elapsed": grid,
            "Operating exposure": exposure,
            metric: values,
            "Block": [blocks[i]["Block"] for i in idx],
        }
    )
    if low is not None and high is not None and np.isfinite(low).any() and np.isfinite(high).any():
        timeline["Lower CI"] = low
        timeline["Upper CI"] = high
    else:
        notices.append("Confidence intervals are unavailable for this saved model.")
    # Display the user's complete profile in its own units, including channels
    # the selected source does not use. Mapped stresses are calculation inputs.
    block_table = pd.DataFrame(schedule(profile, settings["repetitions"])).drop(columns=["Index"])
    for name in (metric, "Lower CI", "Upper CI"):
        if name in timeline:
            block_table[name] = np.interp(ends, grid, timeline[name])
    comparison = pd.DataFrame(
        [
            {"Measure": "Profile", "Value": profile["name"]},
            {"Measure": "Source model", "Value": source["analysis_name"] + " / " + source["model"]},
            {"Measure": "Elapsed (" + profile["unit"] + ")", "Value": float(grid[-1])},
            {
                "Measure": "Operating exposure (" + profile["unit"] + ")",
                "Value": float(exposure[-1]),
            },
            {"Measure": metric + " at mission end", "Value": float(values[-1])},
        ]
    )
    comparison["Value"] = comparison["Value"].astype(str)
    return MissionResult(
        deepcopy(source),
        profile,
        settings["repetitions"],
        profile["unit"],
        metric,
        timeline,
        block_table,
        comparison,
        notices,
        confidence,
    )


def chart(result, show_ci=True):
    t = result.timeline
    fig = go.Figure()
    if show_ci and "Lower CI" in t:
        fig.add_trace(
            go.Scatter(
                x=t.Elapsed,
                y=t["Upper CI"],
                mode="lines",
                line=dict(width=0),
                showlegend=False,
                hoverinfo="skip",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=t.Elapsed,
                y=t["Lower CI"],
                mode="lines",
                line=dict(width=0),
                fill="tonexty",
                fillcolor="rgba(8,127,114,.14)",
                name=f"{result.confidence:.0%} pointwise CI",
            )
        )
    fig.add_trace(
        go.Scatter(
            x=t.Elapsed,
            y=t[result.metric],
            mode="lines",
            line=dict(color="#087f72", width=3),
            name=result.metric,
            customdata=t.Block,
            hovertemplate="%{x:.6g}<br>%{y:.6g}<br>%{customdata}<extra></extra>",
        )
    )
    fig.update_layout(
        template="plotly_white",
        height=470,
        margin=dict(l=15, r=15, t=20, b=20),
        xaxis_title="Elapsed time (" + result.unit + ")",
        yaxis_title=result.metric,
        legend=dict(orientation="h", y=-0.2),
    )
    if result.metric == "Reliability":
        fig.update_yaxes(range=[0, 1], tickformat=".0%")
    return fig


def profile_chart(result):
    fig = go.Figure()
    blocks = result.blocks
    from plotly.subplots import make_subplots

    cs = result.profile["channels"]
    fig = make_subplots(
        rows=len(cs) + 1,
        cols=1,
        shared_xaxes=True,
        subplot_titles=["Duty fraction"] + [channel_label(c) for c in cs],
    )
    x = np.array([[r.Start, r.End] for r in blocks.itertuples()]).ravel()
    for i, key in enumerate(["Duty"] + ["Stress" + str(i + 1) for i in range(len(cs))]):
        fig.add_trace(
            go.Scatter(x=x, y=np.repeat(blocks[key], 2), mode="lines", name=key, showlegend=False),
            row=i + 1,
            col=1,
        )
    fig.update_layout(
        template="plotly_white", height=220 * (len(cs) + 1), margin=dict(l=15, r=15, t=30, b=25)
    )
    fig.update_xaxes(title_text="Elapsed time (" + result.unit + ")", row=len(cs) + 1, col=1)
    return fig


def pack_result(result):
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{
            k: table(v) if isinstance(v, pd.DataFrame) else deepcopy(v)
            for k, v in vars(result).items()
        },
    }


def profile_frame(profile):
    names = {"Duration": "Duration (" + profile["unit"] + ")", "Duty": "Duty fraction"}
    names.update(
        {"Stress" + str(i + 1): channel_label(c) for i, c in enumerate(profile["channels"])}
    )
    columns = ["Block", "Duration", "Duty"] + [
        "Stress" + str(i + 1) for i in range(len(profile["channels"]))
    ]
    return pd.DataFrame(profile["rows"], columns=columns).rename(columns=names)


def block_frame(result):
    names = {
        "Duration": "Duration (" + result.unit + ")",
        "Start": "Start (" + result.unit + ")",
        "End": "End (" + result.unit + ")",
        "Duty": "Duty fraction",
    }
    names.update(
        {"Stress" + str(i + 1): channel_label(c) for i, c in enumerate(result.profile["channels"])}
    )
    return result.blocks.rename(columns=names)


def unpack_result(payload):
    from snapshots import restore_table

    return MissionResult(
        **{
            k: restore_table(payload[k])
            if k in {"timeline", "blocks", "comparison"}
            else deepcopy(payload[k])
            for k in MissionResult.__dataclass_fields__
        }
    )


def report_sections(run):
    from reports import static_chart

    r = unpack_result(run["result"])
    blocks = block_frame(r)
    outcome = ["Repeat", "Block", "End (" + r.unit + ")", r.metric] + [
        c for c in ("Lower CI", "Upper CI") if c in blocks
    ]
    schedule_columns = [
        c
        for c in blocks
        if c
        not in {r.metric, "Lower CI", "Upper CI", "Start (" + r.unit + ")", "End (" + r.unit + ")"}
    ]
    summary = pd.concat(
        [
            r.comparison,
            pd.DataFrame(
                [
                    {"Measure": "Profile version", "Value": r.profile["revision"]},
                    {"Measure": "Repetitions", "Value": r.repetitions},
                    {"Measure": "Source run", "Value": r.source["run_id"]},
                ]
            ),
        ],
        ignore_index=True,
    )
    return (
        summary,
        static_chart(chart(r, run["view"].get("show_ci", True))),
        [("Mission blocks", blocks[schedule_columns]), ("Block predictions", blocks[outcome])],
        r.notices + NOTES + REFERENCES,
    )


def create_analysis(doc, source=None):
    from projects import identifier, new_analysis

    result = deepcopy(doc)
    dataset_id = identifier()
    result["datasets"].append(
        {"id": dataset_id, "name": "Mission specification", "workspace": "mission", "rows": []}
    )

    def unique(base, entries):
        names = {x["name"] for x in entries}
        name = base
        i = 2
        while name in names:
            name = f"{base} {i}"
            i += 1
        return name

    profile = new_profile(
        source,
        unique(
            (source["analysis_name"] + " · profile") if source else "Mission profile",
            result.get("profiles", []),
        ),
    )
    result.setdefault("profiles", []).append(profile)
    a = new_analysis(
        dataset_id,
        unique(
            (source["analysis_name"] + " · mission") if source else "Mission analysis",
            result["analyses"],
        ),
        "mission",
    )
    from organization import inherit

    inherit(doc, a, source["analysis_id"] if source else None)
    inherit(doc, profile, source["analysis_id"] if source else None)
    a["settings"].update(
        mission_source=deepcopy(source), profile=deepcopy(profile), unit=profile["unit"]
    )
    result["analyses"].append(a)
    result["active_analysis"] = a["id"]
    return result


def create_test_plan(doc, run):
    from projects import identifier, new_analysis

    r = unpack_result(run["result"])
    if r.metric != "Reliability":
        raise ValueError("Pass/fail reliability planning requires a lifetime model.")
    result = deepcopy(doc)
    dataset_id = identifier()
    result["datasets"].append(
        {
            "id": dataset_id,
            "name": r.profile["name"] + " test specification",
            "workspace": "planning",
            "rows": [],
        }
    )
    a = new_analysis(dataset_id, r.profile["name"] + " · test plan", "planning")
    from organization import inherit

    inherit(doc, a, run["analysis_id"])
    a["settings"].update(
        mode="Plan a test",
        mission=float(r.timeline.Elapsed.iloc[-1]),
        unit=r.unit,
        conditions="Mission profile: " + r.profile["name"],
        criterion="Completes the full ordered mission profile without failure.",
        mission_profile_source={
            "run_id": run["id"],
            "analysis_id": run["analysis_id"],
            "analysis_name": run["analysis_name"],
            "profile": deepcopy(r.profile),
            "repetitions": r.repetitions,
            "model": deepcopy(r.source),
        },
    )
    a["notes"] = (
        "Mission profile and model are pinned to saved run "
        + run["id"]
        + ". Sample size uses the entered target reliability and confidence, not the model prediction."
    )
    result["analyses"].append(a)
    result["active_analysis"] = a["id"]
    return result
