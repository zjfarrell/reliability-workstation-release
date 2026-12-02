"""Descriptive NHPP diagnostics computed from immutable fitted histories."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go

VIEWS = [
    "Diagnostics · Observed vs fitted counts",
    "Diagnostics · Count residuals",
    "Diagnostics · Event-time P–P",
    "Diagnostics · Rescaled gaps",
]
NOTES = [
    "Diagnostics describe the selected fitted power law over observed exposure only. Count residuals are N(t)-M(t); end-count Pearson residuals are [N(T)-M(T)]/sqrt(M(T)). Fitted parameters make these residuals dependent. No normal-reference cutoff, pass/fail decision or goodness-of-fit p-value is inferred.",
    "Conditional on each system event count under a fixed-end NHPP, transformed failure ages U=M(t)/M(T)=(t/T)^beta have a uniform distribution before sorting. The event-time P-P plot compares these transformed ages with pooled midpoint ranks. It checks timing shape; it cannot check count scale or prove comparable systems. End-count diagnostics check scale separately. More failures give a system more weight in the pooled P-P plot.",
    "Rescaled complete gaps are M(t_i)-M(t_(i-1)), with t_0=0 separately for each system. A known correct NHPP transforms to a unit-rate Poisson process. Fixed observation ends censor the final gap, and selecting only completed gaps favors short gaps. The line at one is a process reference, not a finite-sample mean target. No naive exponential goodness-of-fit test or independence test is applied to fitted, stopped histories.",
    "Repeated failure ages are retained, produce zero gaps, and may reflect rounded or grouped timestamps rather than independent continuous-time events. Censored tails are lower bounds on the next complete gap; they never count as failures. Sparse histories offer limited diagnostic evidence.",
    "References: https://www.itl.nist.gov/div898/handbook/apr/section1/apr172.htm ; https://www.itl.nist.gov/div898/handbook/apr/section2/apr22.htm ; https://pmc.ncbi.nlm.nih.gov/articles/PMC12416029/",
]
SYSTEM_COLUMNS = [
    "System",
    "End",
    "Observed failures",
    "Fitted failures",
    "Count residual",
    "Pearson residual",
    "Tied failure ages",
]
EVENT_COLUMNS = [
    "System",
    "Time",
    "Event number",
    "Event",
    "Fitted cumulative count",
    "Rescaled gap",
    "Conditional event position",
    "Empirical position",
]


def cumulative(model, times):
    """M(0)=0, with explicit unsupported tails rather than clipped estimates."""
    t = np.asarray(times, dtype=float)
    out = np.zeros_like(t)
    positive = t > 0
    logs = model["log_mcf"] + model["beta"] * (np.log(t[positive]) - np.log(model["reference"]))
    if np.any(~np.isfinite(logs)) or np.any(logs > 690):
        raise ValueError("Fitted counts fall outside the supported diagnostic range.")
    out[positive] = np.where(logs < -745, 0.0, np.exp(np.maximum(logs, -745)))
    return out


def tables(result, system="All systems"):
    systems = (
        result.systems
        if system == "All systems"
        else result.systems[result.systems.System == system]
    )
    if systems.empty:
        raise ValueError("Choose a system in the fitted analysis.")
    empty = (pd.DataFrame(columns=SYSTEM_COLUMNS), pd.DataFrame(columns=EVENT_COLUMNS))
    if result.model is None:
        return *empty, ["Fit a growth model to use model diagnostics."]
    if result.events.empty:
        return *empty, [
            "This saved result has no event-level history. Run analysis once to enable diagnostics."
        ]
    counts = []
    events = []
    notices = []
    for row in systems.itertuples(index=False):
        g = result.events[result.events.System == row.System]
        failures = np.sort(g.loc[g.Event == "Failure", "Time"].to_numpy(dtype=float))
        end = float(row.End)
        if len(failures) != row.Failures:
            return *empty, ["Saved event history is incomplete. Run analysis again."]
        m = cumulative(result.model, failures)
        expected = float(cumulative(result.model, [end])[0])
        n = len(failures)
        count_residual = n - expected
        counts.append(
            [
                row.System,
                end,
                n,
                expected,
                count_residual,
                count_residual / np.sqrt(expected) if expected > 0 else None,
                n - len(np.unique(failures)),
            ]
        )
        last_time = 0.0
        for i, (t, value) in enumerate(zip(failures, m, strict=False), 1):
            # Stable subtraction for closely spaced high cumulative counts.
            delta = (
                value
                if last_time == 0
                else value * (-np.expm1(result.model["beta"] * np.log(last_time / t)))
            )
            events.append(
                [
                    row.System,
                    float(t),
                    i,
                    "Failure",
                    float(value),
                    float(delta),
                    float(np.exp(result.model["beta"] * np.log(t / end))),
                    None,
                ]
            )
            last_time = float(t)
        if end > last_time:
            delta = (
                expected
                if last_time == 0
                else expected * (-np.expm1(result.model["beta"] * np.log(last_time / end)))
            )
            events.append(
                [row.System, end, n + 1, "Censored tail", expected, float(delta), None, None]
            )
    counts = pd.DataFrame(counts, columns=SYSTEM_COLUMNS)
    events = pd.DataFrame(events, columns=EVENT_COLUMNS)
    event_indices = (
        events[events.Event == "Failure"]
        .sort_values("Conditional event position", kind="stable")
        .index
    )
    if len(event_indices):
        events.loc[event_indices, "Empirical position"] = (
            np.arange(len(event_indices)) + 0.5
        ) / len(event_indices)
    if counts["Tied failure ages"].sum():
        notices.append("Tied failure ages produce zero gaps; check timestamp precision.")
    if counts["Observed failures"].sum() < 10:
        notices.append("Fewer than 10 failures: diagnostic patterns may be inconclusive.")
    if counts["Observed failures"].eq(0).any():
        notices.append(
            "Zero-failure histories contribute end-count residuals and censored tails, not P–P points."
        )
    return counts, events, notices


def chart(result, unit, view, system="All systems"):
    if view not in VIEWS:
        raise ValueError("Choose a supported diagnostic plot.")
    fig = go.Figure()
    try:
        counts, events, notices = tables(result, system)
    except ValueError as exc:
        counts = pd.DataFrame()
        events = pd.DataFrame()
        notices = [str(exc)]
    if counts.empty:
        fig.add_annotation(
            text=notices[0], xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False
        )
        fig.update_layout(template="plotly_white", height=460)
        return fig
    xlabel = ylabel = ""
    axes = {}
    if view == VIEWS[0]:
        x = counts["Fitted failures"].to_numpy()
        y = counts["Observed failures"].to_numpy()
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="markers",
                name="Systems",
                text=counts.System,
                marker=dict(size=10, color="#087f72"),
                hovertemplate="%{text}<br>Fitted: %{x:.4g}<br>Observed: %{y:.4g}<extra></extra>",
            )
        )
        limit = max(float(max(x)), float(max(y)), 1.0) * 1.05
        fig.add_trace(
            go.Scatter(
                x=[0, limit],
                y=[0, limit],
                mode="lines",
                name="Agreement",
                line=dict(color="#75839a", dash="dot"),
            )
        )
        xlabel = "Fitted failures at each observation end"
        ylabel = "Observed failures"
        axes = {"range": [0, limit]}
    elif view == VIEWS[1]:
        for row in counts.itertuples(index=False):
            times = events[
                (events.System == row.System) & (events.Event == "Failure")
            ].Time.to_numpy()
            grid = np.unique(np.r_[np.linspace(0, row.End, 160), times])
            expected = cumulative(result.model, grid)
            before = np.searchsorted(times, grid, side="left")
            after = np.searchsorted(times, grid, side="right")
            x = []
            y = []
            for t, m, a, b in zip(grid, expected, before, after, strict=False):
                x.append(t)
                y.append(a - m)
                if a != b:
                    x.append(t)
                    y.append(b - m)
            fig.add_trace(go.Scatter(x=x, y=y, mode="lines", name=row.System))
        fig.add_trace(
            go.Scatter(
                x=[0, float(counts.End.max())],
                y=[0, 0],
                mode="lines",
                name="Zero residual",
                line=dict(color="#75839a", dash="dot"),
            )
        )
        xlabel = "Operating age (" + unit + ")"
        ylabel = "Observed − fitted cumulative failures"
    elif view == VIEWS[2]:
        for name, g in events[events.Event == "Failure"].groupby("System", sort=False):
            fig.add_trace(
                go.Scatter(
                    x=g["Conditional event position"].to_numpy(),
                    y=g["Empirical position"].to_numpy(dtype=float),
                    mode="markers",
                    name=name,
                    customdata=g.Time.to_numpy(),
                    hovertemplate="Transformed age: %{x:.4g}<br>Empirical rank: %{y:.4g}<br>Age: %{customdata:.6g}<extra>%{fullData.name}</extra>",
                )
            )
        fig.add_trace(
            go.Scatter(
                x=[0, 1],
                y=[0, 1],
                mode="lines",
                name="Uniform reference",
                line=dict(color="#75839a", dash="dot"),
            )
        )
        if not (events.Event == "Failure").any():
            fig.add_annotation(
                text="No failure-time points",
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.6,
                showarrow=False,
            )
        xlabel = "Fitted conditional event position M(t) / M(T)"
        ylabel = "Empirical midpoint rank"
        axes = {"range": [0, 1]}
    else:
        for name, g in events.groupby("System", sort=False):
            for event, symbol in [("Failure", "circle"), ("Censored tail", "triangle-up")]:
                subset = g[g.Event == event]
                if subset.empty:
                    continue
                fig.add_trace(
                    go.Scatter(
                        x=subset["Event number"].to_numpy(),
                        y=subset["Rescaled gap"].to_numpy(),
                        mode="markers",
                        name=name + " · " + event,
                        marker=dict(symbol=symbol, size=8),
                    )
                )
        fig.add_trace(
            go.Scatter(
                x=[0, float(events["Event number"].max()) + 1],
                y=[1, 1],
                mode="lines",
                name="Unit-rate process reference",
                line=dict(color="#75839a", dash="dot"),
            )
        )
        xlabel = "Interval number within each system"
        ylabel = "Rescaled interval ΔM (dimensionless)"
    fig.update_layout(
        template="plotly_white",
        height=460,
        margin=dict(l=20, r=20, t=20, b=25),
        xaxis=dict(title=xlabel, **axes),
        yaxis=dict(title=ylabel, **axes),
        legend=dict(orientation="h", y=-0.23),
    )
    return fig
