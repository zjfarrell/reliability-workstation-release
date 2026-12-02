"""Independent stress–strength interference with stable probability-domain integration."""

import warnings
from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.integrate import IntegrationWarning, quad
from scipy.stats import norm

from explorer import DEFAULT_PARAMETERS, distribution
from explorer import saved_sources as life_sources
from models import MODEL_SPECS

ROLES = {"s": "Stress A", "t": "Strength A", "u": "Stress B", "v": "Strength B"}
SETTINGS = {"unit": "MPa", "compare_enabled": False}
for prefix in ROLES:
    capacity = prefix in {"t", "v"}
    centre = 90.0 if prefix == "v" else 80.0 if capacity else 50.0
    bank = deepcopy(DEFAULT_PARAMETERS)
    for name, p in bank.items():
        family = MODEL_SPECS[name].family
        if family in {"Normal", "Gumbel"}:
            p.update(mu=centre, sigma=10.0 if capacity else 8.0)
        elif family == "Lognormal":
            p.update(mu=float(np.log(centre)), sigma=0.2)
        elif family == "Exponential":
            p["Lambda"] = 1 / centre
        elif family == "Gamma":
            p.update(alpha=centre / 4, beta=4.0)
        elif family != "Beta":
            p.update(alpha=centre, beta=3.0)
    SETTINGS.update(
        {prefix + "_model": "Normal", prefix + "_parameters": bank, prefix + "_source": None}
    )
VIEW = {"selected": "Design A", "plot_view": "Distribution overlap", "show_overlap": True}
NOTES = [
    "Failure means stress exceeds strength: P(stress > strength). Load and capacity must be independent and expressed in the same physical quantity and unit. Correlation is not modeled.",
    "The probability applies to one independent load–capacity pairing. It is not a repeated-cycle, fatigue, cumulative-damage, or lifetime failure probability.",
    "The shaded density overlap is a visual comparison, not the probability of failure. The failure-contribution curve is strength density multiplied by stress survival; its full integral equals failure probability.",
    "Parameters are fixed point estimates, including values copied from saved fits. These results do not include fitted-parameter uncertainty or confidence intervals.",
    "Normal/Normal uses the exact independent-normal formula. Other pairs use adaptive integration on the probability scale, cross-checked in both directions. Numerical resolution is not a statistical confidence interval; unresolved rare probabilities are labeled explicitly.",
    "Normal and minimum Gumbel retain their full support, including negative values. Beta uses the dimensionless 0–1 scale. Displayed plots cover central quantiles; calculations use the full distributions.",
]


def saved_sources(runs):
    from source_tracking import latest_runs

    runs = latest_runs(runs)
    sources = life_sources(runs)
    seen = set()
    for run in runs:
        if run["result"].get("workspace") != "explorer":
            continue
        for scenario in run["result"]["scenarios"]:
            identity = (run["analysis_id"], scenario["label"])
            if identity in seen:
                continue
            seen.add(identity)
            source = {
                "run_id": run["id"],
                "analysis_id": run["analysis_id"],
                "scenario": scenario["label"],
                "analysis_name": run["analysis_name"] + " / " + scenario["label"],
                "saved_at": run["created_at"],
                "model": scenario["model"],
                "parameters": deepcopy(scenario["parameters"]),
                "unit": run["settings"]["unit"],
                "data_hash": run["data_hash"],
            }
            sources[run["id"] + " / " + scenario["label"]] = source
    return sources


def _integral(base, other, survival):
    # Split near transitions of the other distribution, including narrow or
    # widely separated pairs; bounded integrands avoid singular densities.
    levels = np.r_[
        1e-12, 1e-9, 1e-6, 0.001, 0.01, 0.1, 0.5, 0.9, 0.99, 0.999, 1 - 1e-6, 1 - 1e-9, 1 - 1e-12
    ]
    with np.errstate(all="ignore"):
        points = np.unique(np.r_[levels, base.cdf(other.ppf(levels))])
    # Coalesce almost-identical breakpoints; sub-ulp intervals near 1 can
    # make QUADPACK report bad integrand behavior even for smooth Beta pairs.
    points = np.unique(np.round(points[np.isfinite(points)], 12))
    points = points[(points > 0) & (points < 1)]
    fn = other.sf if survival else other.cdf

    def integrand(q):
        value = float(fn(base.ppf(q)))
        if not np.isfinite(value):
            raise ValueError("Unresolved stress–strength integration. Adjust the parameters.")
        return value

    try:
        with warnings.catch_warnings(), np.errstate(all="ignore"):
            warnings.simplefilter("error", IntegrationWarning)
            value, error = quad(
                integrand, 0, 1, points=points, epsabs=2e-11, epsrel=1e-8, limit=250
            )
    except (IntegrationWarning, OverflowError) as exc:
        raise ValueError(
            "Stress–strength integration did not converge for these parameters."
        ) from exc
    return float(value), float(error)


def probability(stress_name, stress_params, strength_name, strength_params):
    stress = distribution(stress_name, stress_params)
    strength = distribution(strength_name, strength_params)
    if stress.support()[1] <= strength.support()[0]:
        return {
            "failure": 0.0,
            "reliability": 1.0,
            "resolution": 0.0,
            "method": "Disjoint supports",
        }
    if strength.support()[1] <= stress.support()[0]:
        return {
            "failure": 1.0,
            "reliability": 0.0,
            "resolution": 0.0,
            "method": "Disjoint supports",
        }
    if stress_name == strength_name == "Normal":
        z = (strength_params["mu"] - stress_params["mu"]) / np.hypot(
            stress_params["sigma"], strength_params["sigma"]
        )
        failure, reliability = float(norm.sf(z)), float(norm.cdf(z))
        return {
            "failure": failure,
            "reliability": reliability,
            "resolution": float(np.finfo(float).tiny) if min(failure, reliability) == 0 else 0.0,
            "method": "Exact independent Normal/Normal",
        }
    # P(S>C) = E[F_C(S)] = E[SF_S(C)]. Integrate the complement separately
    # rather than losing small survival probabilities through subtraction.
    p1, e1 = _integral(strength, stress, True)
    p2, e2 = _integral(stress, strength, False)
    r, er = _integral(strength, stress, False)
    discrepancy = max(abs(p1 - p2), abs(p1 + r - 1))
    if discrepancy > max(1e-8, 10 * (e1 + e2 + er)):
        raise ValueError("Stress–strength integration could not be verified for these parameters.")
    resolution = max(1e-10, 8 * max(e1, e2, er), discrepancy)
    if resolution > 1e-6:
        raise ValueError("Stress–strength integration is too imprecise for these parameters.")
    return {
        "failure": float(np.clip((p1 + p2) / 2, 0, 1)),
        "reliability": float(np.clip(r, 0, 1)),
        "resolution": float(resolution),
        "method": "Adaptive probability integration",
    }


def probability_label(value, resolution=0.0, multiplier=100.0, suffix="%", complement=None):
    if resolution > 0 and value < resolution:
        return f"Below ~{resolution * multiplier:.3g}{suffix}"
    if resolution > 0 and value > 1 - resolution:
        return f"≈{multiplier:g}{suffix}"
    # Distinguish rounding to 100% from genuinely disjoint supports.
    rounded = f"{value * multiplier:.6g}"
    if float(rounded) == multiplier and (value < 1 or (complement is not None and complement > 0)):
        return f"≈{multiplier:g}{suffix}"
    return rounded + suffix


@dataclass
class StressStrengthResult:
    designs: list
    comparison: pd.DataFrame
    parameters: pd.DataFrame
    notices: list
    workspace: str = "stress_strength"


def calculate(settings):
    unit = settings["unit"].strip()
    if not unit or len(unit) > 40:
        raise ValueError("Enter a shared unit, up to 40 characters.")
    designs, rows, parameter_rows, notices = [], [], [], []
    for label, sp, cp in [("Design A", "s", "t")] + (
        [("Design B", "u", "v")] if settings["compare_enabled"] else []
    ):
        roles = {}
        for role, prefix in [("stress", sp), ("strength", cp)]:
            name = settings[prefix + "_model"]
            params = deepcopy(settings[prefix + "_parameters"][name])
            dist = distribution(name, params)
            if MODEL_SPECS[name].family == "Beta" and unit != "fraction":
                raise ValueError(
                    "Beta uses the dimensionless 0–1 scale. Set the shared unit to fraction."
                )
            with np.errstate(all="ignore"):
                low, high = dist.ppf([0.0001, 0.9999])
            if not np.isfinite([low, high]).all() or high <= low:
                raise ValueError(
                    f"{label} {role}: parameters produce an unresolved plotting range."
                )
            source = deepcopy(settings.get(prefix + "_source"))
            if source and source["unit"] != unit:
                raise ValueError(
                    f"{label} {role}: saved source uses {source['unit']}; the shared unit is {unit}. Match the units or explicitly detach the source before entering converted parameters."
                )
            roles[role] = {
                "model": name,
                "parameters": params,
                "source": source,
                "lower": float(low),
                "upper": float(high),
            }
            parameter_rows.extend(
                {"Design": label, "Role": role.title(), "Parameter": k, "Value": v}
                for k, v in params.items()
            )
            below = float(dist.cdf(0))
            if below > 1e-8:
                notices.append(
                    f"{label} {role}: {below:.3%} probability is below zero; the model is not truncated."
                )
            if source:
                modified = source["model"] != name or source["parameters"] != params
                notices.append(
                    f"{label} {role}: {'modified from' if modified else 'parameters from'} {source['analysis_name']} / {source['model']} · saved {source['saved_at'][:19]} · run {source['run_id'][:8]}."
                )
        result = probability(
            roles["stress"]["model"],
            roles["stress"]["parameters"],
            roles["strength"]["model"],
            roles["strength"]["parameters"],
        )
        designs.append({"label": label, **roles, **result})
        rows.append(
            {
                "Design": label,
                "Stress": roles["stress"]["model"],
                "Strength": roles["strength"]["model"],
                "Failure probability": probability_label(
                    result["failure"], result["resolution"], complement=result["reliability"]
                ),
                "Reliability": probability_label(
                    result["reliability"], result["resolution"], complement=result["failure"]
                ),
                "Failures per million": probability_label(
                    result["failure"], result["resolution"], 1e6, "", result["reliability"]
                ),
                "Method": result["method"],
            }
        )
        if (
            result["resolution"] > 0
            and min(result["failure"], result["reliability"]) < result["resolution"]
        ):
            notices.append(
                f"{label}: the smaller probability is below numerical resolution (~{result['resolution']:.3g}); it is not an exact zero."
            )
    return StressStrengthResult(designs, pd.DataFrame(rows), pd.DataFrame(parameter_rows), notices)


def chart(
    result, unit="MPa", selected="Design A", plot_view="Distribution overlap", show_overlap=True
):
    design = next(d for d in result.designs if d["label"] == selected)
    stress = distribution(design["stress"]["model"], design["stress"]["parameters"])
    strength = distribution(design["strength"]["model"], design["strength"]["parameters"])
    low = min(design["stress"]["lower"], design["strength"]["lower"])
    high = max(design["stress"]["upper"], design["strength"]["upper"])
    q = np.linspace(0.0001, 0.9999, 700)
    x = np.unique(np.r_[np.linspace(low, high, 800), stress.ppf(q), strength.ppf(q)])
    with np.errstate(all="ignore"):
        a, b = stress.pdf(x), strength.pdf(x)
        contribution = np.exp(strength.logpdf(x) + stress.logsf(x))
    a = np.where(np.isfinite(a), a, np.nan)
    b = np.where(np.isfinite(b), b, np.nan)
    fig = go.Figure()
    if plot_view == "Failure contribution":
        y = np.where(np.isfinite(contribution), contribution, np.nan)
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="lines",
                name="Strength density × stress survival",
                line={"color": "#b05a26", "width": 2.5},
            )
        )
    else:
        y = np.r_[a, b]
        if show_overlap:
            fig.add_trace(
                go.Scatter(
                    x=x,
                    y=np.zeros(len(x)),
                    mode="lines",
                    line={"width": 0},
                    showlegend=False,
                    hoverinfo="skip",
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=x,
                    y=np.minimum(a, b),
                    mode="lines",
                    line={"width": 0},
                    fill="tonexty",
                    fillcolor="rgba(192,128,61,0.20)",
                    name="Density overlap",
                )
            )
        fig.add_trace(
            go.Scatter(
                x=x,
                y=a,
                mode="lines",
                name="Stress · " + design["stress"]["model"],
                line={"color": "#c8803d", "width": 2.5},
            )
        )
        fig.add_trace(
            go.Scatter(
                x=x,
                y=b,
                mode="lines",
                name="Strength · " + design["strength"]["model"],
                line={"color": "#087f72", "width": 2.5},
            )
        )
    ymax = float(np.nanmax(y)) if np.isfinite(y).any() else 0.0
    fig.update_layout(
        template="plotly_white",
        height=440,
        margin={"l": 20, "r": 20, "t": 20, "b": 25},
        xaxis={"title": f"Load / capacity ({unit})", "range": [low, high]},
        yaxis={
            "title": "Failure contribution density"
            if plot_view == "Failure contribution"
            else "Probability density",
            "range": [0, max(ymax, 1e-12) * 1.1],
        },
        legend={"orientation": "h", "y": -0.18},
    )
    return fig


def pack_result(result):
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{
            k: table(v) if k in {"comparison", "parameters"} else v for k, v in vars(result).items()
        },
    }


def unpack_result(payload):
    from snapshots import restore_table

    return StressStrengthResult(
        **{
            k: restore_table(payload[k]) if k in {"comparison", "parameters"} else payload[k]
            for k in StressStrengthResult.__dataclass_fields__
        }
    )


def report_sections(run):
    from reports import static_chart

    result = unpack_result(run["result"])
    summary = pd.DataFrame(
        [
            ["Shared unit", run["settings"]["unit"]],
            ["Failure event", "Stress > strength"],
            ["Dependence", "Independent"],
            ["Displayed design", run["view"]["selected"]],
        ],
        columns=["Measure", "Value"],
    )
    estimates = result.comparison.melt(id_vars=["Design"], var_name="Measure", value_name="Value")
    return (
        summary,
        static_chart(chart(result, run["settings"]["unit"], **run["view"])),
        [("Design comparison", estimates), ("Distribution parameters", result.parameters)],
        result.notices + NOTES,
    )
