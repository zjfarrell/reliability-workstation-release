"""Parameter-driven distribution exploration using reliability's parameter conventions."""

import warnings
from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import stats
from scipy.integrate import IntegrationWarning, quad

from estimates import parse_percentiles
from models import MODEL_SPECS as MODEL_SPECS
from models import STANDARD_MODELS as STANDARD_MODELS

BASE = {
    "Weibull": {"alpha": 1000.0, "beta": 2.0},
    "Lognormal": {"mu": 6.9, "sigma": 0.5},
    "Exponential": {"Lambda": 0.001},
    "Gamma": {"alpha": 500.0, "beta": 2.0},
    "Normal": {"mu": 1000.0, "sigma": 200.0},
    "Gumbel": {"mu": 1000.0, "sigma": 200.0},
    "Loglogistic": {"alpha": 1000.0, "beta": 3.0},
    "Beta": {"alpha": 2.0, "beta": 5.0},
}
DEFAULT_PARAMETERS = {
    name: {**BASE[spec.family], **({"gamma": 0.0} if spec.shifted else {})}
    for name, spec in MODEL_SPECS.items()
    if name in STANDARD_MODELS
}
SETTINGS = {
    "unit": "hours",
    "confidence": 95,
    "e_model": "Weibull",
    "e_parameters": deepcopy(DEFAULT_PARAMETERS),
    "e_source": None,
    "c_model": "Lognormal",
    "c_parameters": deepcopy(DEFAULT_PARAMETERS),
    "c_source": None,
    "compare_enabled": False,
    "target": 1000.0,
    "age": 500.0,
    "life_percentiles": "10, 50, 90",
    "sample_size": 100,
    "seed": 42,
    "censor_enabled": False,
    "censor_time": 1000.0,
}
VIEW = {"selected": "Scenario A", "plot_view": "Survival"}
PLOTS = ["Survival", "Failure probability", "Density", "Failure rate", "Cumulative hazard"]
PARAMETER_LABELS = {
    "alpha": "Scale α",
    "beta": "Shape β",
    "mu": "Location μ",
    "sigma": "Spread σ",
    "Lambda": "Rate λ",
    "gamma": "Threshold γ",
}
NOTES = [
    "Parameters are treated as fixed, including values copied from saved fits. Curves and estimates exclude fitted-parameter uncertainty; no confidence bands are claimed.",
    "Remaining life is E[T − age | T > age], conditional on having survived the entered age. It is unavailable when survival or numerical integration cannot be resolved; some heavy-tailed models have infinite means.",
    "Simulated observations are independent draws from Scenario A. A fixed observation end applies right censoring: values beyond it are recorded as Censored. These synthetic data are not evidence of demonstrated reliability.",
    "Normal and minimum Gumbel distributions can generate negative values; those samples are retained for export and cannot be sent to Life Data. Beta uses the dimensionless 0–1 scale.",
]


def distribution(name, parameters):
    if name not in STANDARD_MODELS:
        raise ValueError("Choose a supported standard distribution.")
    p = {k: parameters[k] for k in DEFAULT_PARAMETERS[name]}
    for k, v in p.items():
        if isinstance(v, bool) or not isinstance(v, (int, float, np.number)) or not np.isfinite(v):
            raise ValueError(f"{name}: {k} must be a finite number.")
        if k in {"alpha", "beta", "sigma", "Lambda"} and not 1e-9 <= v <= 1e12:
            raise ValueError(f"{name}: {k} must be between 0.000000001 and 1,000,000,000,000.")
        if k in {"mu", "gamma"} and abs(v) > 1e12:
            raise ValueError(f"{name}: {k} is outside the supported range.")
    family = MODEL_SPECS[name].family
    loc = p.get("gamma", 0.0)
    if family == "Weibull":
        return stats.weibull_min(p["beta"], scale=p["alpha"], loc=loc)
    if family == "Lognormal":
        if abs(p["mu"]) > 700:
            raise ValueError("Lognormal μ must be between −700 and 700.")
        return stats.lognorm(p["sigma"], scale=np.exp(p["mu"]), loc=loc)
    if family == "Exponential":
        return stats.expon(scale=1 / p["Lambda"], loc=loc)
    if family == "Gamma":
        return stats.gamma(p["beta"], scale=p["alpha"], loc=loc)
    if family == "Normal":
        return stats.norm(loc=p["mu"], scale=p["sigma"])
    if family == "Gumbel":
        return stats.gumbel_l(loc=p["mu"], scale=p["sigma"])
    if family == "Loglogistic":
        return stats.fisk(p["beta"], scale=p["alpha"], loc=loc)
    return stats.beta(p["alpha"], p["beta"])


def source_from_run(run, name):
    if run["result"].get("workspace", "life") != "life" or name not in STANDARD_MODELS:
        raise ValueError("Use a saved standard Life Data distribution.")
    parameters = {
        k: float(run["result"]["fits"][name]["parameters"].get(k, 0.0))
        for k in DEFAULT_PARAMETERS[name]
    }
    distribution(name, parameters)
    return {
        "run_id": run["id"],
        "analysis_name": run["analysis_name"],
        "saved_at": run["created_at"],
        "model": name,
        "parameters": parameters,
        "unit": run["settings"]["unit"],
        "data_hash": run["data_hash"],
    }


def saved_sources(runs):
    sources, seen = {}, set()
    from source_tracking import latest_runs

    runs = latest_runs(runs)
    for run in runs:
        for name in run["result"].get("fits", {}):
            identity = (run["analysis_id"], name)
            if identity in seen:
                continue
            try:
                source = source_from_run(run, name)
            except (ValueError, KeyError):
                continue
            sources[run["id"] + " / " + name] = source
            seen.add(identity)
    return sources


def value_label(value):
    if value is None or np.isnan(value):
        return "Unavailable"
    if np.isposinf(value):
        return "Infinite"
    if np.isneginf(value):
        return "−Infinite"
    return f"{value:.8g}"


def remaining_life(dist, name, params, age):
    log_survival = float(dist.logsf(age))
    if not np.isfinite(log_survival) or log_survival < -700:
        return np.nan
    if MODEL_SPECS[name].family == "Loglogistic" and params["beta"] <= 1:
        return np.inf
    q25, q75 = dist.ppf([0.25, 0.75])
    scale = max(float(q75 - q25), float(abs(q75)) * 0.01, 1e-12)
    if not np.isfinite(scale):
        return np.nan
    upper = dist.support()[1]
    limit = (upper - age) / scale if np.isfinite(upper) else np.inf
    if limit <= 0:
        return np.nan
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", IntegrationWarning)
            integral, error = quad(
                lambda u: float(np.exp(min(0.0, dist.logsf(age + scale * u) - log_survival))),
                0.0,
                limit,
                epsabs=1e-8,
                epsrel=1e-7,
                limit=250,
            )
        if error > max(1e-7, abs(integral) * 1e-5) or not np.isfinite(integral):
            return np.nan
        return integral * scale
    except (IntegrationWarning, ValueError, OverflowError):
        return np.nan


@dataclass
class ExplorerResult:
    scenarios: list
    comparison: pd.DataFrame
    quantiles: pd.DataFrame
    parameters: pd.DataFrame
    sample: pd.DataFrame
    notices: list
    workspace: str = "explorer"


def calculate(settings):
    quantiles = parse_percentiles(settings["life_percentiles"])
    for key in ["target", "age"]:
        if (
            not isinstance(settings[key], (int, float))
            or not np.isfinite(settings[key])
            or settings[key] < 0
        ):
            raise ValueError("Target and survived age must be finite, nonnegative values.")
    n, seed = settings["sample_size"], settings["seed"]
    if isinstance(n, bool) or not isinstance(n, (int, np.integer)) or not 1 <= n <= 10000:
        raise ValueError("Sample size must be a whole number from 1 to 10,000.")
    if (
        isinstance(seed, bool)
        or not isinstance(seed, (int, np.integer))
        or not 0 <= seed <= 2**32 - 1
    ):
        raise ValueError("Seed must be a whole number from 0 to 4,294,967,295.")
    if settings["censor_enabled"] and (
        not np.isfinite(settings["censor_time"]) or settings["censor_time"] <= 0
    ):
        raise ValueError("The censoring time must be positive and finite.")
    scenarios, rows, percentiles, params, notices = [], [], [], [], []
    for prefix, label in [("e", "Scenario A")] + (
        [("c", "Scenario B")] if settings["compare_enabled"] else []
    ):
        name = settings[prefix + "_model"]
        p = deepcopy(settings[prefix + "_parameters"][name])
        dist = distribution(name, p)
        if MODEL_SPECS[name].family == "Beta" and settings["unit"] != "fraction":
            raise ValueError(
                "Beta uses the dimensionless 0–1 scale. Select fraction as the unit for both scenarios."
            )
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            low, high = dist.ppf([0.001, 0.999])
            if not np.isfinite([low, high]).all() or high <= low:
                raise ValueError(
                    f"{label}: parameters produce an unresolved plotting range. Adjust the scale or shape."
                )
            mean, variance = dist.stats(moments="mv")
            if MODEL_SPECS[name].family == "Loglogistic":
                if p["beta"] <= 1:
                    mean = np.inf
                if p["beta"] <= 2:
                    variance = np.inf
            mrl = remaining_life(dist, name, p, settings["age"])
            below = float(dist.cdf(0))
            source = settings.get(prefix + "_source")
            scenario = {
                "label": label,
                "model": name,
                "parameters": p,
                "source": deepcopy(source),
                "lower": float(low),
                "upper": float(high),
            }
            scenarios.append(scenario)
            rows.append(
                {
                    "Scenario": label,
                    "Distribution": name,
                    "Mean": value_label(float(mean)),
                    "Std. deviation": value_label(float(np.sqrt(variance))),
                    "Median": value_label(float(dist.median())),
                    "Reliability at target": f"{float(dist.sf(settings['target'])):.4%}",
                    "Mean remaining life": value_label(mrl),
                }
            )
            for q, t in zip(quantiles, dist.ppf(quantiles), strict=False):
                percentiles.append(
                    {
                        "Scenario": label,
                        "Failure percentile (%)": q * 100,
                        "Life": value_label(float(t)),
                    }
                )
            params.extend(
                {"Scenario": label, "Parameter": k, "Value": float(v)} for k, v in p.items()
            )
        if below > 1e-8:
            notices.append(
                f"{label}: {below:.2%} probability is below zero; this distribution is not truncated."
            )
        if np.isnan(mrl):
            notices.append(f"{label}: remaining life is unavailable at the entered survived age.")
        if source:
            modified = (
                source["model"] != name
                or source["parameters"] != p
                or source["unit"] != settings["unit"]
            )
            notices.append(
                f"{label}: {'modified from' if modified else 'parameters from'} {source['analysis_name']} / {source['model']} · saved {source['saved_at'][:19]} · run {source['run_id'][:8]}."
            )
    primary = distribution(scenarios[0]["model"], scenarios[0]["parameters"])
    with np.errstate(all="ignore"):
        raw = primary.rvs(size=n, random_state=np.random.default_rng(seed))
    if not np.isfinite(raw).all():
        raise ValueError(
            "Parameters produce nonfinite simulated values. Adjust the parameters before generating a sample."
        )
    censored = (
        (raw > settings["censor_time"]) if settings["censor_enabled"] else np.zeros(n, dtype=bool)
    )
    times = np.where(censored, settings["censor_time"], raw)
    sample = pd.DataFrame(
        {"Time": times, "Status": np.where(censored, "Censored", "Failed"), "Count": 1}
    )
    if (times < 0).any():
        notices.append(
            "The simulated sample contains negative times. Download is available; Life Data transfer is disabled."
        )
    return ExplorerResult(
        scenarios,
        pd.DataFrame(rows),
        pd.DataFrame(percentiles),
        pd.DataFrame(params),
        sample,
        notices,
    )


def chart(result, unit="hours", plot_view="Survival", **kwargs):
    figure = go.Figure()
    low = min(s["lower"] for s in result.scenarios)
    high = max(s["upper"] for s in result.scenarios)
    low = min(0.0, low)
    maximum = 0.0
    for scenario, color in zip(result.scenarios, ["#087f72", "#c8803d"], strict=False):
        dist = distribution(scenario["model"], scenario["parameters"])
        # Each curve retains its quantile resolution when scales differ greatly.
        x = np.unique(np.r_[np.linspace(low, high, 600), dist.ppf(np.linspace(0.001, 0.999, 400))])
        with np.errstate(all="ignore"):
            y = {
                "Survival": dist.sf,
                "Failure probability": dist.cdf,
                "Density": dist.pdf,
                "Failure rate": lambda t, dist=dist: np.exp(dist.logpdf(t) - dist.logsf(t)),
                "Cumulative hazard": lambda t, dist=dist: -dist.logsf(t),
            }[plot_view](x)
        y = np.where(np.isfinite(y), y, np.nan)
        if np.isfinite(y).any():
            maximum = max(maximum, float(np.nanmax(y)))
        figure.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="lines",
                name=scenario["label"] + " · " + scenario["model"],
                line={"color": color, "width": 2.5},
                connectgaps=False,
            )
        )
    ymax = 1.02 if plot_view in ["Survival", "Failure probability"] else max(maximum, 1e-12) * 1.08
    figure.update_layout(
        template="plotly_white",
        height=440,
        margin={"l": 20, "r": 20, "t": 20, "b": 25},
        xaxis={"title": f"Value ({unit})", "range": [low, high]},
        yaxis={"title": plot_view, "range": [0, ymax]},
        legend={"orientation": "h", "y": -0.18},
    )
    if plot_view in ["Survival", "Failure probability"]:
        figure.update_yaxes(tickformat=".0%")
    return figure


def pack_result(result):
    from snapshots import table

    tables = {"comparison", "quantiles", "parameters", "sample"}
    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{k: table(v) if k in tables else v for k, v in vars(result).items()},
    }


def unpack_result(payload):
    from snapshots import restore_table

    tables = {"comparison", "quantiles", "parameters", "sample"}
    return ExplorerResult(
        **{
            k: restore_table(payload[k]) if k in tables else payload[k]
            for k in ExplorerResult.__dataclass_fields__
        }
    )


def transfer_to_life(doc, result, settings, source_run_id):
    """Append a new dataset and analysis without modifying existing observations."""
    from projects import frame_rows, identifier, new_analysis

    if result.sample.Time.lt(0).any() or not np.isfinite(result.sample.Time).all():
        raise ValueError(
            "Life Data requires nonnegative, finite times. Negative samples cannot be transferred."
        )
    target = deepcopy(doc)
    dataset_id = identifier()
    model = result.scenarios[0]["model"]
    target["datasets"].append(
        {
            "id": dataset_id,
            "name": f"Simulated {model} · seed {settings['seed']}",
            "engineering_evidence": {
                "origin": "Synthetic",
                "reference": f"Distribution Explorer run {source_run_id}; seed {settings['seed']}",
            },
            "workspace": "life",
            "rows": frame_rows(result.sample),
            "simulation_source": {
                "run_id": source_run_id,
                "seed": settings["seed"],
                "scenario": deepcopy(result.scenarios[0]),
            },
        }
    )
    analysis = new_analysis(dataset_id, f"Simulated {model}", "life")
    from organization import inherit

    inherit(doc, analysis)
    analysis["settings"].update(unit=settings["unit"], models=[model])
    analysis["view"]["selected"] = model
    analysis["notes"] = (
        f"Synthetic data from Distribution Explorer, saved run {source_run_id}; seed {settings['seed']}. Not observed test evidence."
    )
    target["analyses"].append(analysis)
    target["active_analysis"] = analysis["id"]
    return target


def report_sections(run):
    from reports import static_chart

    result = unpack_result(run["result"])
    settings = run["settings"]
    summary = pd.DataFrame(
        [
            ["Unit", settings["unit"]],
            ["Target", settings["target"]],
            ["Survived age", settings["age"]],
            ["Sample size", settings["sample_size"]],
            ["Seed", settings["seed"]],
            ["Right censoring", settings["censor_time"] if settings["censor_enabled"] else "None"],
            ["Simulated failures", int((result.sample.Status == "Failed").sum())],
            ["Simulated censored", int((result.sample.Status == "Censored").sum())],
        ],
        columns=["Measure", "Value"],
    )
    # Vertical estimates avoid squeezing seven wide columns into a printed page.
    estimates = result.comparison.melt(
        id_vars=["Scenario", "Distribution"], var_name="Measure", value_name="Value"
    ).drop(columns="Distribution")
    return (
        summary,
        static_chart(chart(result, settings["unit"], **run["view"])),
        [
            ("Parameters", result.parameters),
            ("Estimates", estimates),
            ("Life percentiles", result.quantiles),
        ],
        result.notices + NOTES,
    )
