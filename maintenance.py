"""Long-run renewal cost for Weibull age replacement (perfect restoration)."""

import math
from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.optimize import brentq
from scipy.special import gamma, gammainc

from minimal_repair import SETTINGS as MINIMAL_SETTINGS

SETTINGS = {
    "unit": "hours",
    "currency": "USD",
    "maintenance_source": None,
    "alpha": 1000.0,
    "beta": 2.5,
    "preventive_cost": 100.0,
    "corrective_cost": 500.0,
    "current_interval": 750.0,
}

SETTINGS.update(MINIMAL_SETTINGS)
VIEW = {"selected": "Age replacement", "plot_view": "Cost per operating time"}
NOTES = [
    "Age replacement: replace at failure or at planned age T, whichever occurs first. Every replacement resets age to zero. Lifetimes are independent and identically distributed Weibull 2P. This is perfect restoration, not minimal repair, block replacement or imperfect maintenance.",
    "Long-run cost per operating time = [Cp S(T) + Cf (1 - S(T))] / integral_0^T S(t) dt. Cp and Cf are the total costs of preventive and corrective replacement. Include parts, labor and monetized downtime/consequences in each cost without double-counting. Replacement duration is excluded from the operating-time denominator; no calendar availability estimate is made.",
    "Run-to-failure cost per operating time = Cf / mean lifetime. For Weibull beta <= 1, or Cp >= Cf, preventive age replacement gives no lower long-run cost. No finite replacement age is recommended in those cases.",
    "The optimum is an unconstrained continuous age for a new item, not remaining life for an already-aged item or a whole-number work schedule. The current interval is evaluated separately. Inputs and fitted parameters are fixed point values: no parameter-uncertainty bounds, discounting, fleet scheduling or safety requirement is inferred.",
    "Saved Life Data Weibull 2P fits are pinned copies including their original time unit and provenance. The recurrent-event Crow-AMSAA beta is not a Weibull lifetime shape and is not used as a source.",
    "Renewal cost equation matches the reliability library optimal_replacement_time q=0 model: https://reliability.readthedocs.io/en/latest/Optimal%20replacement%20time.html. The optimum here is solved continuously rather than selected from the library grid.",
]


def number(value, name, low, high):
    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, (int, float, np.number))
        or not np.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"{name} must be between {low:g} and {high:g}.")
    return float(value)


def source_from_run(run):
    if run["result"].get("workspace", "life") != "life" or "Weibull" not in run["result"].get(
        "fits", {}
    ):
        raise ValueError("Use a saved Life Data Weibull 2P fit.")
    from model_library import maintenance_source, reference

    return maintenance_source(reference(run, "Weibull"))


def saved_sources(runs):
    sources = {}
    seen = set()
    from source_tracking import latest_runs

    runs = latest_runs(runs)
    for run in runs:
        if run["analysis_id"] in seen:
            continue
        try:
            source = source_from_run(run)
        except (ValueError, KeyError, TypeError):
            continue
        sources[source["run_id"]] = source
        seen.add(run["analysis_id"])
    return sources


def normalized_terms(x, beta):
    """SF, CDF and restricted mean in scale units, stable at either tail."""
    x = np.asarray(x, dtype=float)
    logz = beta * np.log(x)
    z = np.exp(np.minimum(logz, math.log(1e4)))
    sf = np.exp(-z)
    cdf = -np.expm1(-z)
    integral = gamma(1 + 1 / beta) * gammainc(1 / beta, z)
    small = logz < math.log(1e-5)
    integral = np.where(small, x * (1 - z / (beta + 1) + z * z / (2 * (2 * beta + 1))), integral)
    return sf, cdf, integral


def evaluate(interval, alpha, beta, cp, cf):
    sf, cdf, integral = normalized_terms(np.asarray(interval) / alpha, beta)
    mean = alpha * integral
    cost = cp * sf + cf * cdf
    return cost / mean, mean, sf, cdf


def optimum(alpha, beta, cp, cf):
    if beta <= 1 or cp >= cf:
        return None
    # Solve the stationary equation in log-age/scale. Normalized costs avoid
    # subtracting two large monetary values and avoid a truncated search grid.
    ratio = cp / cf

    def score(logx):
        x = math.exp(logx)
        sf, cdf, integral = normalized_terms(x, beta)
        loglhs = math.log1p(-ratio) + math.log(beta) + (beta - 1) * logx + math.log(float(integral))
        rhs = ratio * float(sf) + float(cdf)
        return loglhs - math.log(rhs)

    lower = -50.0
    upper = 0.0
    while score(lower) > 0 and lower > -600:
        lower -= 10.0
    while score(upper) < 0 and upper < 600:
        upper += 10.0
    if score(upper) < 0:
        raise ValueError(
            "The optimal age is outside the supported numerical range. Check costs and Weibull shape."
        )
    logage = math.log(alpha) + brentq(score, lower, upper, xtol=1e-12)
    if abs(logage) > 690:
        raise ValueError("The optimal age is outside the supported numerical range.")
    return float(math.exp(logage))


@dataclass
class MaintenanceResult:
    unit: str
    currency: str
    alpha: float
    beta: float
    preventive_cost: float
    corrective_cost: float
    current_interval: float
    optimal_interval: float | None
    optimal_rate: float
    run_to_failure_rate: float | None
    savings_percent: float
    comparison: pd.DataFrame
    curve: pd.DataFrame
    source: dict | None
    notices: list
    workspace: str = "maintenance"
    policy: str = "Age replacement"


def calculate(s):
    if s.get("maintenance_policy", "Age replacement") != "Age replacement":
        from minimal_repair import POLICY
        from minimal_repair import calculate as minimal_calculate

        if s["maintenance_policy"] != POLICY:
            raise ValueError("Choose a supported maintenance policy.")
        return minimal_calculate(s)
    source = deepcopy(s.get("maintenance_source"))
    if source and s["unit"] != source["unit"]:
        raise ValueError("Use the saved fit’s original time unit.")
    alpha = number(source["alpha"] if source else s["alpha"], "Weibull scale", 1e-9, 1e15)
    beta = number(source["beta"] if source else s["beta"], "Weibull shape", 0.1, 100.0)
    cp = number(s["preventive_cost"], "Preventive cost", 1e-9, 1e15)
    cf = number(s["corrective_cost"], "Corrective cost", 1e-9, 1e15)
    current = number(s["current_interval"], "Current replacement interval", 1e-9, 1e15)
    unit = str(s["unit"]).strip()
    currency = str(s["currency"]).strip()
    if not unit or len(unit) > 50 or not currency or len(currency) > 20:
        raise ValueError("Enter short, nonempty time and currency labels.")
    mean = alpha * gamma(1 + 1 / beta)
    baseline = float(cf / mean)
    age = optimum(alpha, beta, cp, cf)
    rate = float(evaluate(age, alpha, beta, cp, cf)[0]) if age is not None else baseline
    savings = max(0.0, 100 * (baseline - rate) / baseline)
    notices = []
    if age is None:
        notices.append(
            "No finite preventive replacement age reduces cost under these assumptions; run to failure has the lowest long-run cost."
        )
    elif savings < 1e-6:
        notices.append("The theoretical saving is negligible at the displayed precision.")
    rows = []
    for label, t in [
        ("Current interval", current),
        ("Optimal age replacement", age),
        ("Run to failure", None),
    ]:
        if t is None:
            cost, cycle, pm, cm = baseline, mean, 0.0, 1.0
        else:
            cost, cycle, pm, cm = (float(v) for v in evaluate(t, alpha, beta, cp, cf))
        rows.append(
            {
                "Policy": label
                if label != "Optimal age replacement" or age is not None
                else "Recommended: run to failure",
                "Replacement age": t,
                "Cost per " + unit: cost,
                "Expected operating cycle": cycle,
                "Preventive replacements (%)": 100 * pm,
                "Failure replacements (%)": 100 * cm,
                "Expected cost per cycle": cp * pm + cf * cm,
            }
        )
    # Cover both entered and optimized ages without imposing a search cap.
    anchors = [alpha, current] + ([age] if age is not None else [])
    lo = max(min(anchors) * 0.05, 1e-300)
    hi = min(max(anchors) * 2, 1e300)
    times = np.unique(np.r_[np.geomspace(lo, hi, 301), anchors])
    rates = evaluate(times, alpha, beta, cp, cf)[0]
    if not np.isfinite(rates).all():
        raise ValueError("Cost curve is outside the supported numerical range.")
    curve = pd.DataFrame({"Replacement age": times, "Cost per " + unit: rates})
    return MaintenanceResult(
        unit,
        currency,
        alpha,
        beta,
        cp,
        cf,
        current,
        age,
        rate,
        baseline,
        savings,
        pd.DataFrame(rows),
        curve,
        source,
        notices,
    )


def chart(r, **view):
    fig = go.Figure()
    x = r.curve.iloc[:, 0].to_numpy()
    y = r.curve.iloc[:, 1].to_numpy()
    fig.add_trace(
        go.Scatter(x=x, y=y, mode="lines", name=r.policy, line=dict(color="#087f72", width=3))
    )
    if r.run_to_failure_rate is not None and r.run_to_failure_rate > 0:
        fig.add_trace(
            go.Scatter(
                x=np.array([x[0], x[-1]]),
                y=np.array([r.run_to_failure_rate] * 2),
                mode="lines",
                name="Run to failure"
                if r.policy == "Age replacement"
                else "No scheduled renewal: limiting rate",
                line=dict(color="#707070", dash="dash"),
            )
        )
    fig.add_trace(
        go.Scatter(
            x=np.array([r.current_interval]),
            y=np.array([r.comparison.iloc[0, 2]]),
            mode="markers",
            name="Current interval",
            marker=dict(color="#be7539", size=10),
        )
    )
    if r.optimal_interval is not None:
        fig.add_trace(
            go.Scatter(
                x=np.array([r.optimal_interval]),
                y=np.array([r.optimal_rate]),
                mode="markers",
                name="Optimal interval",
                marker=dict(color="#276b9a", size=11, symbol="diamond"),
            )
        )
    fig.update_layout(
        template="plotly_white",
        height=470,
        margin=dict(l=10, r=15, t=20, b=10),
        legend=dict(orientation="h", y=-0.25),
        xaxis=dict(
            title="Replacement age (" + r.unit + ")",
            type="log",
            range=np.log10([x[0], x[-1]]).tolist(),
        ),
        yaxis=dict(
            title=r.currency + " per operating " + r.unit,
            type="log",
            range=[
                math.log10(
                    min(y.min(), r.run_to_failure_rate)
                    if r.run_to_failure_rate is not None and r.run_to_failure_rate > 0
                    else y.min()
                )
                - 0.1,
                math.log10(
                    max(y.max(), r.run_to_failure_rate)
                    if r.run_to_failure_rate is not None and r.run_to_failure_rate > 0
                    else y.max()
                )
                + 0.1,
            ],
        ),
    )
    return fig


def pack_result(r):
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{
            k: table(v) if k in {"comparison", "curve"} else deepcopy(v) for k, v in vars(r).items()
        },
    }


def unpack_result(p):
    from snapshots import restore_table

    return MaintenanceResult(
        **{
            k: restore_table(p[k]) if k in {"comparison", "curve"} else deepcopy(p[k])
            for k in MaintenanceResult.__dataclass_fields__
            if k in p
        }
    )


def report_sections(run):
    from reports import static_chart

    r = unpack_result(run["result"])
    rows = [
        ["Policy", "Age replacement; both replacements restore as good as new"],
        ["Time unit", r.unit],
        ["Currency / cost unit", r.currency],
        ["Weibull scale", r.alpha],
        ["Weibull shape", r.beta],
        ["Preventive replacement cost", r.preventive_cost],
        ["Corrective replacement cost", r.corrective_cost],
        ["Optimal age", r.optimal_interval if r.optimal_interval is not None else "Run to failure"],
        ["Minimum cost per operating " + r.unit, r.optimal_rate],
        ["Saving vs run to failure (%)", r.savings_percent],
    ]
    if r.policy != "Age replacement":
        from minimal_repair import summary

        rows = summary(r)
    if r.source:
        rows.extend(
            [
                ["Source analysis", r.source["analysis_name"]],
                ["Source model", r.source["model"]],
                ["Source run", r.source["run_id"]],
                ["Source saved", r.source["saved_at"]],
                ["Source data hash", r.source["data_hash"]],
            ]
        )
    else:
        rows.append(
            [
                "Model source",
                "Specified Weibull parameters"
                if r.policy == "Age replacement"
                else "Specified power-law NHPP parameters",
            ]
        )
    table = r.comparison.melt(id_vars="Policy", var_name="Measure", value_name="Value")
    return (
        pd.DataFrame(rows, columns=["Measure", "Value"]),
        static_chart(chart(r)),
        [("Policy comparison", table)],
        r.notices + notes(r),
    )


def notes(r):
    if r.policy == "Age replacement":
        return NOTES
    from minimal_repair import NOTES as minimal_notes

    return minimal_notes
