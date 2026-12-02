"""Recurrent-event MCF and common-process Crow–AMSAA NHPP maximum likelihood."""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from reliability.Repairable_systems import MCF_nonparametric
from scipy.optimize import brentq
from scipy.special import logsumexp
from scipy.stats import norm

SETTINGS = {
    "unit": "hours",
    "confidence": 95,
    "growth_method": "Crow–AMSAA MLE",
    "history_scope": "All systems",
}
VIEW = {
    "selected": "Crow–AMSAA",
    "plot_view": "Cumulative failures",
    "diagnostic_system": "All systems",
    "target_enabled": False,
    "target_mtbf": 100.0,
    "target_kind": "Instantaneous",
    "forecast_multiple": 1.0,
    "show_hpp": False,
    "show_mcf": True,
    "show_mcf_ci": False,
    "show_fitted_ci": True,
}
COLUMNS = ["System", "Time", "Status"]
ASSUMPTIONS = [
    "Times are cumulative operating ages from a common age zero, not gaps between failures. Every system needs one End row, including systems with no failures. Observation ends must be independent of the failure process.",
    "MCF estimates average cumulative failures per system, adjusting for different observation ends. Its approximate pointwise bounds use the reliability library; the selected confidence is two-sided. Single-system MCF bounds are unavailable.",
    "Crow–AMSAA fits a common power-law nonhomogeneous Poisson process to independent systems, using every failure and observation end (ordinary MLE, without small-sample bias correction). It assumes independent increments and comparable systems; repairs do not reset age.",
    "M(t) = M(T) × (t/T)^β. β < 1 indicates decreasing failure intensity; β > 1 increasing intensity. β is a recurrent-event trend parameter, not a fitted Weibull lifetime shape.",
    "Fitted bounds are approximate, two-sided, pointwise log-scale intervals from observed information. They describe the mean process, not prediction limits for an individual system. No clear trend means the β interval includes 1.",
]


def data_frame(rows):
    if not len(rows):
        return pd.DataFrame(
            {
                "System": pd.Series(dtype=str),
                "Time": pd.Series(dtype=float),
                "Status": pd.Series(dtype=str),
            }
        )
    frame = pd.DataFrame(rows)
    return frame.reindex(columns=COLUMNS)


def example():
    histories = [[5, 10, 15, 17], [6, 13, 17, 19], [12, 20, 25, 26], [13, 15, 24], [16, 22, 25, 28]]
    return pd.DataFrame(
        [
            {
                "System": f"S{i}",
                "Time": float(t),
                "Status": "End" if j == len(times) - 1 else "Failure",
            }
            for i, times in enumerate(histories, 1)
            for j, t in enumerate(times)
        ]
    )


def validate_data(frame):
    if not set(COLUMNS).issubset(frame.columns):
        raise ValueError("Use System, Time, and Status columns.")
    if frame.empty or len(frame) > 10000:
        raise ValueError("Enter between 1 and 10,000 history rows.")
    data = frame[COLUMNS].copy()
    if data.System.isna().any() or data.System.astype(str).str.strip().eq("").any():
        raise ValueError("Enter a system ID on every row.")
    data.System = data.System.astype(str).str.strip()
    if data.System.str.len().gt(100).any():
        raise ValueError("System IDs must contain at most 100 characters.")
    if data.Time.map(lambda v: isinstance(v, (bool, np.bool_))).any():
        raise ValueError("Times must be positive numbers.")
    data.Time = pd.to_numeric(data.Time, errors="coerce")
    if (~np.isfinite(data.Time) | (data.Time < 1e-9) | (data.Time > 1e15)).any():
        raise ValueError("Times must be between 0.000000001 and 1,000,000,000,000,000.")
    # Explicit words only; do not guess the meaning of numeric status codes.
    data.Status = (
        data.Status.astype(str).str.strip().str.lower().map({"failure": "Failure", "end": "End"})
    )
    if data.Status.isna().any():
        raise ValueError("Status must be Failure or End.")
    for system, group in data.groupby("System", sort=False):
        ends = group.loc[group.Status == "End", "Time"]
        if len(ends) != 1:
            raise ValueError(f"{system}: enter exactly one End row.")
        if (group.Time > ends.iloc[0]).any():
            raise ValueError(f"{system}: a failure occurs after its observation end.")
    # Repeated failure ages are retained as separate recorded events.
    data.Time = data.Time.astype(float)
    return data.reset_index(drop=True)


@dataclass
class RepairableResult:
    confidence: float
    systems: pd.DataFrame
    mcf: pd.DataFrame
    comparison: pd.DataFrame
    parameters: pd.DataFrame
    model: dict | None
    notices: list
    workspace: str = "repairable"
    method: str = "Crow–AMSAA MLE"
    trends: pd.DataFrame = field(default_factory=pd.DataFrame)
    events: pd.DataFrame = field(default_factory=pd.DataFrame)


def fit_growth(failures, ends, confidence):
    """Profile likelihood for independent NHPP histories with fixed end times.

    Work in u=log M(T), beta with T=max(ends); avoids time-power overflow.
    The exposure term is exp(u) * sum((end/T)**beta), not pooled calendar time.
    """
    count = len(failures)
    if count < 2:
        raise ValueError("Crow–AMSAA needs at least two recorded failures.")
    reference = float(max(ends))
    log_end = np.log(ends) - np.log(reference)
    log_fail = np.log(failures) - np.log(reference)

    def score(beta):
        weights = np.exp(beta * log_end - logsumexp(beta * log_end))
        return 1 / beta + log_fail.mean() - weights @ log_end

    if score(1e6) >= 0 or score(1e-6) <= 0:
        raise ValueError(
            "Crow–AMSAA has no supported finite fit; failures may be concentrated at the observation end."
        )
    beta = float(brentq(score, 1e-6, 1e6, xtol=1e-12))
    weights = np.exp(beta * log_end - logsumexp(beta * log_end))
    u = float(np.log(count) - logsumexp(beta * log_end))
    information = count * np.array(
        [[1.0, weights @ log_end], [weights @ log_end, 1 / beta**2 + weights @ (log_end**2)]]
    )
    covariance = np.linalg.inv(information)
    if not np.isfinite(covariance).all() or np.linalg.eigvalsh(covariance).min() <= 0:
        raise ValueError("Crow–AMSAA information is singular; uncertainty cannot be estimated.")
    z = norm.ppf((1 + confidence) / 2)
    spread = float(z * np.sqrt(covariance[1, 1]) / beta)
    if spread > 700:
        raise ValueError("Crow–AMSAA uncertainty exceeds the supported numerical range.")
    lower, upper = beta * np.exp([-spread, spread])
    trend = "Improving" if upper < 1 else "Worsening" if lower > 1 else "No clear trend"
    return {
        "reference": reference,
        "log_mcf": u,
        "beta": beta,
        "covariance": covariance.tolist(),
        "beta_lower": float(lower),
        "beta_upper": float(upper),
        "trend": trend,
    }


def predictions(model, times, confidence, intensity=False):
    t = np.asarray(times, dtype=float)
    logx = np.log(t) - np.log(model["reference"])
    beta = model["beta"]
    log_y = model["log_mcf"] + beta * logx
    derivative = logx
    if intensity:
        log_y = log_y + np.log(beta) - np.log(t)
        derivative = logx + 1 / beta
    gradient = np.column_stack([np.ones(len(t)), derivative])
    if model.get("covariance") is None:
        y = np.where(log_y < 700, np.exp(np.clip(log_y, -745, 700)), np.nan)
        return y, np.full_like(y, np.nan), np.full_like(y, np.nan)
    variance = np.einsum("ij,jk,ik->i", gradient, np.asarray(model["covariance"]), gradient)
    spread = norm.ppf((1 + confidence) / 2) * np.sqrt(np.maximum(0, variance))

    def finite_exp(logv):
        values = np.exp(np.clip(logv, -745, 700))
        return np.where(logv > 700, np.nan, values)

    return finite_exp(log_y), finite_exp(log_y - spread), finite_exp(log_y + spread)


def analyze(
    frame, confidence=95, growth_method=SETTINGS["growth_method"], history_scope="All systems"
):
    data = validate_data(frame)
    if history_scope != "All systems":
        data = data[data.System == history_scope]
        if data.empty:
            raise ValueError("Select a system present in the histories.")
    if isinstance(confidence, bool) or not np.isfinite(confidence) or not 0 < confidence < 100:
        raise ValueError("Confidence must be between 0% and 100%.")
    ci = confidence / 100
    systems, histories = [], []
    for system, group in data.groupby("System", sort=False):
        failures = sorted(group.loc[group.Status == "Failure", "Time"].tolist())
        end = float(group.loc[group.Status == "End", "Time"].iloc[0])
        histories.append(failures + [end])
        systems.append({"System": system, "Failures": len(failures), "End": end})
    systems = pd.DataFrame(systems)
    failures = data.loc[data.Status == "Failure", "Time"].to_numpy()
    columns = ["Time", "At risk", "MCF", "Lower", "Upper"]
    notices = []
    mcf = pd.DataFrame(columns=columns)
    if len(failures):
        # Library CI is one-sided. Convert for the requested central interval.
        fit = MCF_nonparametric(histories, CI=(1 + ci) / 2, print_results=False, show_plot=False)
        mcf = pd.DataFrame(
            {
                "Time": np.asarray(fit.time, dtype=float),
                "MCF": np.asarray(fit.MCF, dtype=float),
                "Lower": np.asarray(fit.lower, dtype=float),
                "Upper": np.asarray(fit.upper, dtype=float),
            }
        )
        mcf["At risk"] = [int((systems.End >= t).sum()) for t in mcf.Time]
        mcf = mcf[columns]
        if len(systems) == 1:
            mcf[["Lower", "Upper"]] = np.nan
            notices.append("MCF confidence bounds require multiple independent systems.")
    else:
        notices.append(
            "No failures recorded. The observed MCF is zero; a growth model cannot be estimated. HPP rate bounds remain available."
        )
    model = None
    parameters = pd.DataFrame(columns=["Parameter", "Estimate", "Lower", "Upper"])
    try:
        from repairable_methods import fit_method

        model = fit_method(growth_method, failures, systems.End.to_numpy(), mcf, ci)
        mean, lo, hi = predictions(model, [model["reference"]], ci)
        parameters = pd.DataFrame(
            [
                ["Trend β", model["beta"], model["beta_lower"], model["beta_upper"]],
                ["M(T) · mean failures at latest end", mean[0], lo[0], hi[0]],
            ],
            columns=parameters.columns,
        )
    except ValueError as exc:
        notices.append(str(exc))
    if 0 < len(failures) < 10:
        notices.append(
            "Fewer than 10 failures: growth estimates and approximate intervals may be imprecise."
        )
    summary = [
        ["Systems", len(systems)],
        ["Failures", len(failures)],
        ["Total operating exposure", float(systems.End.sum())],
        ["Latest observation end", float(systems.End.max())],
        ["Confidence (two-sided)", f"{confidence:g}%"],
        ["Growth method", growth_method],
        ["Trend", model["trend"] if model else "Unavailable"],
    ]
    from repairable_methods import interarrival_points, trend_table

    if growth_method == "MCF least squares":
        notices.append(
            "MCF regression intervals approximate correlated empirical points as independent."
        )
    if model and model.get("covariance") is None:
        notices.append("Fitted curve confidence intervals are unavailable for this estimator.")
    return RepairableResult(
        ci,
        systems,
        mcf,
        pd.DataFrame(summary, columns=["Measure", "Value"]),
        parameters,
        model,
        notices,
        method=growth_method,
        trends=trend_table(data, ci),
        events=interarrival_points(data),
    )


def step_coordinates(times, values, end):
    return np.r_[0, np.repeat(times, 2), end], np.r_[0, 0, np.repeat(values, 2)] if len(
        values
    ) else np.array([0.0, 0.0])


def chart(
    result,
    unit="hours",
    plot_view="Cumulative failures",
    show_mcf=True,
    show_mcf_ci=False,
    show_fitted_ci=True,
    show_hpp=False,
    target_enabled=False,
    target_mtbf=100.0,
    target_kind="Instantaneous",
    forecast_multiple=1.0,
    diagnostic_system="All systems",
    **kwargs,
):
    from repairable_diagnostics import VIEWS
    from repairable_diagnostics import chart as diagnostic_chart

    if plot_view in VIEWS:
        return diagnostic_chart(result, unit, plot_view, diagnostic_system)
    fig = go.Figure()
    observed_end = float(result.systems.End.max())
    if not np.isfinite(forecast_multiple) or not 1 <= forecast_multiple <= 100:
        raise ValueError("Projection range must be 1 to 100 times the observed end.")
    end = observed_end * forecast_multiple
    intensity = plot_view == "Failure intensity"
    is_mtbf = "MTBF" in plot_view
    gaps = plot_view == "Interarrival times"
    cumulative = plot_view == "Cumulative failures"

    def band(x, lower, upper, name, color):
        fig.add_trace(
            go.Scatter(
                x=x, y=lower, mode="lines", line={"width": 0}, showlegend=False, hoverinfo="skip"
            )
        )
        fig.add_trace(
            go.Scatter(
                x=x,
                y=upper,
                mode="lines",
                line={"width": 0},
                fill="tonexty",
                fillcolor=color,
                name=name,
            )
        )

    if show_mcf and cumulative:
        empirical = result.mcf.groupby("Time", sort=True).last().reset_index()
        if not empirical.empty:
            x, y = step_coordinates(
                empirical.Time.to_numpy(), empirical.MCF.to_numpy(), observed_end
            )
            if show_mcf_ci and empirical.Lower.notna().any():
                cx, lo = step_coordinates(
                    empirical.Time.to_numpy(), empirical.Lower.to_numpy(), observed_end
                )
                _, hi = step_coordinates(
                    empirical.Time.to_numpy(), empirical.Upper.to_numpy(), observed_end
                )
                band(
                    cx[2:],
                    lo[2:],
                    hi[2:],
                    f"MCF {result.confidence:.0%} CI",
                    "rgba(94,115,135,0.17)",
                )
            fig.add_trace(
                go.Scatter(
                    x=x,
                    y=y,
                    name="Observed MCF",
                    mode="lines",
                    line={"color": "#607589", "dash": "dot"},
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=empirical.Time,
                    y=empirical.MCF,
                    name="Failure ages · MCF",
                    mode="markers",
                    marker={"color": "#607589", "size": 7},
                )
            )
        else:
            fig.add_trace(
                go.Scatter(
                    x=[0, observed_end],
                    y=[0, 0],
                    name="Observed MCF",
                    mode="lines",
                    line={"color": "#607589"},
                )
            )
    if (gaps or plot_view == "Cumulative MTBF") and not result.events.empty:
        for system, g in result.events.groupby("System", sort=False):
            failed = g[g.Event == "Failure"]
            fig.add_trace(
                go.Scatter(
                    x=failed.Time,
                    y=failed.Gap if gaps else failed["Cumulative MTBF"],
                    name=system + " · " + ("Observed gaps" if gaps else "t / failure count"),
                    mode="markers",
                )
            )
            if gaps:
                tail = g[g.Event == "Censored tail"]
                fig.add_trace(
                    go.Scatter(
                        x=tail.Time,
                        y=tail.Gap,
                        name=system + " · Censored tail",
                        mode="markers",
                        marker_symbol="triangle-up",
                    )
                )
    if result.model:
        minimum = max(
            observed_end / 1000,
            float(result.mcf.Time.min())
            if not cumulative and not result.mcf.empty
            else observed_end / 1000,
        )
        times = np.linspace(minimum, end, 300)
        rate_mode = intensity or plot_view == "Instantaneous MTBF" or gaps
        y, lower, upper = predictions(result.model, times, result.confidence, rate_mode)
        if is_mtbf or gaps:
            if rate_mode:
                y, lower, upper = 1 / y, 1 / upper, 1 / lower
            else:
                y, lower, upper = times / y, times / upper, times / lower
        if cumulative:
            times, y, lower, upper = (np.r_[0, a] for a in (times, y, lower, upper))
        if show_fitted_ci and result.model.get("covariance") is not None:
            band(times, lower, upper, f"Fitted {result.confidence:.0%} CI", "rgba(8,127,114,0.17)")
        name = "Crow–AMSAA" if result.method == "Crow–AMSAA MLE" else result.method
        fig.add_trace(
            go.Scatter(
                x=times,
                y=y,
                name=name + (" · 1/intensity" if gaps else ""),
                mode="lines",
                line={"color": "#087f72", "width": 3},
            )
        )
    elif not cumulative:
        fig.add_annotation(
            text="Growth model unavailable",
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            showarrow=False,
        )
    if show_hpp and not result.trends.empty:
        rate = float(result.trends.iloc[0]["HPP rate"])
        x = np.array([0, end])
        if cumulative:
            y = rate * x
        elif intensity:
            y = np.full(2, rate)
        else:
            y = np.full(2, 1 / rate if rate > 0 else np.nan)
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="lines",
                name="HPP constant-rate alternative",
                line=dict(dash="dash", color="#be7539"),
            )
        )
    if target_enabled and is_mtbf and plot_view == target_kind + " MTBF":
        if np.isfinite(target_mtbf) and target_mtbf > 0:
            fig.add_trace(
                go.Scatter(
                    x=np.array([0, end]),
                    y=np.array([target_mtbf, target_mtbf]),
                    mode="lines",
                    name="Target MTBF",
                    line=dict(dash="dot", color="#be7539"),
                )
            )
    values = np.concatenate(
        [np.asarray(t.y, dtype=float) for t in fig.data if len(t.y)] or [np.array([1.0])]
    )
    values = values[np.isfinite(values)]
    ymax = float(max(values)) if len(values) else 1.0
    ylabel = (
        f"Failures per {unit} per system"
        if intensity
        else "Mean cumulative failures per system"
        if cumulative
        else ("Interarrival / reciprocal intensity (" if gaps else "MTBF (") + unit + ")"
    )
    fig.update_layout(
        template="plotly_white",
        height=460,
        margin={"l": 20, "r": 20, "t": 20, "b": 25},
        xaxis={"title": f"Operating age ({unit})", "range": [0, end * 1.03]},
        yaxis={"title": ylabel, "range": [0, max(1e-12, ymax) * 1.1]},
        legend={"orientation": "h", "y": -0.22},
        hovermode="closest",
    )
    return fig


def pack_result(result):
    from snapshots import table

    tables = {"systems", "mcf", "comparison", "parameters", "trends", "events"}
    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{k: table(v) if k in tables else v for k, v in vars(result).items()},
    }


def unpack_result(payload):
    from snapshots import restore_table

    tables = {"systems", "mcf", "comparison", "parameters", "trends", "events"}
    return RepairableResult(
        **{
            k: restore_table(payload[k]) if k in tables else payload[k]
            for k in RepairableResult.__dataclass_fields__
            if k in payload
        }
    )


def report_sections(run):
    from reports import static_chart

    result = unpack_result(run["result"])
    summary = result.comparison.copy()
    summary.loc[len(summary)] = ["Time unit", run["settings"]["unit"]]
    summary.loc[len(summary)] = ["Dataset", run["dataset_name"]]
    summary.loc[len(summary)] = ["Dataset version", run["data_hash"][:12]]
    if result.model:
        rate = float(
            predictions(result.model, [result.model["reference"]], result.confidence, True)[0][0]
        )
        summary.loc[len(summary)] = [
            "Latest failure intensity (per system per " + run["settings"]["unit"] + ")",
            rate,
        ]
        summary.loc[len(summary)] = [
            "Latest instantaneous MTBF (" + run["settings"]["unit"] + ")",
            1 / rate,
        ]
    tables = [("Growth parameters", result.parameters), ("System histories", result.systems)]
    if not result.mcf.empty:
        tables.append(("MCF estimates (last 20 events)", result.mcf.tail(20)))
    from repairable_methods import target_plan

    if not result.trends.empty:
        tables.append(
            (
                "Laplace trend and HPP estimates",
                result.trends.melt(id_vars="System", var_name="Measure", value_name="Value"),
            )
        )
    if run["view"].get("target_enabled"):
        target = target_plan(result, run["view"]["target_mtbf"], run["view"]["target_kind"])
        tables.append(
            ("MTBF target projection", pd.DataFrame(target.items(), columns=["Measure", "Value"]))
        )
    from repairable_diagnostics import NOTES as diagnostic_notes
    from repairable_diagnostics import VIEWS
    from repairable_diagnostics import tables as diagnostic_tables

    extra_notes = []
    if run["view"].get("plot_view") in VIEWS:
        try:
            counts, _events, extra_notes = diagnostic_tables(
                result, run["view"].get("diagnostic_system", "All systems")
            )
            if not counts.empty:
                tables.append(
                    (
                        "Diagnostic system counts",
                        counts.melt(id_vars="System", var_name="Measure", value_name="Value"),
                    )
                )
            summary.loc[len(summary)] = [
                "Diagnostic scope",
                run["view"].get("diagnostic_system", "All systems"),
            ]
        except ValueError as exc:
            extra_notes = [str(exc)]
        extra_notes += diagnostic_notes
    return (
        summary,
        static_chart(chart(result, run["settings"]["unit"], **run["view"])),
        tables,
        result.notices + result_notes(result) + extra_notes,
    )


def result_notes(result):
    from repairable_methods import NOTES

    if result.method == "Crow–AMSAA MLE":
        return ASSUMPTIONS + NOTES
    return [ASSUMPTIONS[0], ASSUMPTIONS[1], ASSUMPTIONS[3]] + NOTES
