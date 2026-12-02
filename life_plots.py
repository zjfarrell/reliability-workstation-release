"""Life-data views with shared coordinates for interactive and printed charts."""

import numpy as np
import plotly.graph_objects as go
from reliability.Distributions import Weibull_Distribution
from reliability.Probability_plotting import plotting_positions

from analysis import distribution_values, fitted_survival_bounds, fitted_time_bounds
from diagnostics import DIAGNOSTIC_VIEWS, diagnostic_chart
from estimates import CI_ORIENTATIONS, confidence_label
from life_data import event_times
from life_diagnostics import VIEWS as ADVANCED_VIEWS
from models import MODEL_SPECS

CURVE_VIEWS = [
    "Survival",
    "Failure probability",
    "Weibull probability",
    "Density",
    "Hazard",
    "Cumulative hazard",
]

PLOT_VIEWS = CURVE_VIEWS + DIAGNOSTIC_VIEWS + ADVANCED_VIEWS
CI_VIEWS = set(CURVE_VIEWS) - {"Density", "Hazard"}
COLORS = {name: spec.color for name, spec in MODEL_SPECS.items()}


def finite(values):
    values = np.asarray(values, dtype=float)
    return np.where(np.isfinite(values), values, np.nan)


def from_survival(survival, view):
    """Monotone transforms; infinite endpoints are gaps on unbounded axes."""
    survival = np.asarray(survival, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        if view == "Survival":
            values = survival
        elif view == "Failure probability":
            values = 1 - survival
        elif view == "Cumulative hazard":
            values = -np.log(survival)
        else:
            values = np.log(-np.log(survival))
    return finite(values)


def model_values(dist, x, view):
    # Evaluate CHF directly to avoid loss of precision when SF saturates.
    method = {
        "Survival": "SF",
        "Failure probability": "CDF",
        "Density": "PDF",
        "Hazard": "HF",
        "Cumulative hazard": "CHF",
        "Weibull probability": "CHF",
    }[view]
    with np.errstate(all="ignore"):
        values = distribution_values(dist, x, method)
        if view == "Weibull probability":
            values = np.log(values)
    return finite(values)


def life_chart(
    result,
    selected,
    data,
    mission,
    unit,
    *,
    plot_view="Survival",
    show_all=False,
    show_points=True,
    show_fitted_ci=True,
    show_km=False,
    show_km_ci=False,
    diagnostic_reference="Observed data",
    show_components=False,
    ci_orientation="Reliability",
    histogram_bins=12,
    contour_span=1.0,
):
    if plot_view not in PLOT_VIEWS:
        raise ValueError(f"Unknown plot view: {plot_view}")
    if ci_orientation not in CI_ORIENTATIONS:
        raise ValueError("Choose Time or Reliability for confidence bounds.")
    if plot_view in DIAGNOSTIC_VIEWS:
        return diagnostic_chart(
            result, selected, data, unit, plot_view, diagnostic_reference, show_all
        )
    if plot_view in ADVANCED_VIEWS:
        from life_diagnostics import histogram_chart, likelihood_chart, probability_chart

        if plot_view == "Distribution probability":
            return probability_chart(
                result, selected, data, unit, show_all, show_points, show_fitted_ci
            )
        if plot_view == "Censor-aware histogram":
            return histogram_chart(result, selected, data, unit, histogram_bins, show_all)
        return likelihood_chart(result, selected, data, contour_span)
    probability = plot_view == "Weibull probability"
    supported_ci = plot_view in CI_VIEWS
    maximum = max(float(data.Time.max()) * 1.15, mission * 1.1)
    # Keep bounded Beta data readable even when an old target is in hours.
    if selected == "Beta":
        maximum = 1.0
    minimum = float(data.loc[data.Time > 0, "Time"].min()) * (0.7 if probability else 0.001)
    if probability and mission > 0:
        minimum = min(minimum, mission * 0.7)
    # A logarithmic grid also preserves detail near the observations when the
    # requested mission is far outside the observed range.
    x = np.unique(
        np.concatenate(
            [
                np.geomspace(minimum, maximum, 350),
                np.linspace(minimum, maximum, 350),
                data.Time.to_numpy(),
            ]
        )
    )
    # Include each visible fitted threshold and points immediately above it,
    # so a shifted density/hazard doesn't interpolate across the onset.
    thresholds = [
        getattr(f.distribution, "gamma", 0)
        for name, f in result.fits.items()
        if name == selected or show_all
    ]
    extra = [t for g in thresholds if g > 0 for t in [g, g + maximum * 1e-6] if t < maximum]
    if selected == "Beta":
        extra += [1 - 1e-6]
    x = np.unique(np.concatenate([x, extra]))
    if plot_view in {"Survival", "Failure probability", "Cumulative hazard"}:
        x = np.insert(x, 0, 0.0)
    fig = go.Figure()
    zero_count = (
        int(data.loc[data.Time == 0, "Count"].sum())
        if "Count" in data
        else int((data.Time == 0).sum())
    )
    if probability and zero_count:
        fig.add_annotation(
            text=f"{zero_count} zero-time failures omitted on log axis",
            x=1,
            y=1,
            xref="paper",
            yref="paper",
            xanchor="right",
            showarrow=False,
        )
    selected_dist = result.fits[selected].distribution
    if plot_view in {"Density", "Hazard"} and getattr(selected_dist, "ZI", 0) > 0:
        fig.add_annotation(
            text=f"Separate failure mass at time zero: {selected_dist.ZI:.1%}",
            x=1,
            y=1,
            xref="paper",
            yref="paper",
            xanchor="right",
            showarrow=False,
        )

    def band(times, lower, upper, name, color, group):
        rgb = ",".join(str(int(color[i : i + 2], 16)) for i in (1, 3, 5))
        fig.add_trace(
            go.Scatter(
                x=times,
                y=upper,
                mode="lines",
                line_width=0,
                hoverinfo="skip",
                showlegend=False,
                legendgroup=group,
            )
        )
        fig.add_trace(
            go.Scatter(
                x=times,
                y=lower,
                mode="lines",
                line_width=0,
                fill="tonexty",
                fillcolor=f"rgba({rgb},0.16)",
                legendgroup=group,
                name=name,
                hoverinfo="skip",
            )
        )

    def transformed_bounds(lower, upper):
        if plot_view == "Survival":
            return lower, upper
        return from_survival(upper, plot_view), from_survival(lower, plot_view)

    km = result.empirical
    if supported_ci and show_km_ci:
        lower, upper = transformed_bounds(km.SF_lower, km.SF_upper)
        band(
            km.xvals,
            lower,
            upper,
            f"Kaplan–Meier {confidence_label(result.confidence)} CI",
            "#75839a",
            "km_ci",
        )
    if supported_ci and show_km:
        fig.add_trace(
            go.Scatter(
                x=km.xvals,
                y=from_survival(km.SF, plot_view),
                mode="lines",
                name="Kaplan–Meier",
                line=dict(color="#75839a", width=2),
            )
        )
    if supported_ci and show_fitted_ci and MODEL_SPECS[selected].curve_ci:
        name = f"{selected} {confidence_label(result.confidence)} CI"
        if ci_orientation == "Time":
            # Sample probability as well as time: a horizontal band must
            # extend across the probability window, not end flat at the
            # first/last plotted time's CDF.
            tail = np.geomspace(1e-6, 0.01, 45)
            q = np.unique(
                np.concatenate(
                    [
                        tail,
                        np.linspace(0.01, 0.99, 180),
                        1 - tail,
                        distribution_values(selected_dist, x, "CDF"),
                    ]
                )
            )
            q = q[np.isfinite(q) & (q > 0) & (q < 1)]
            lower, upper = fitted_time_bounds(selected_dist, q, result.confidence)
            y = from_survival(1 - q, plot_view)
            valid = np.isfinite(lower) & np.isfinite(upper) & np.isfinite(y)
            if probability:
                valid &= (lower > 0) & (upper > 0)
            # Keep matching gaps in the two boundaries; never bridge an
            # unavailable interval or draw a nonpositive time on a log axis.
            lower, upper, y = [np.where(valid, v, np.nan) for v in (lower, upper, y)]
            rgb = ",".join(str(int(COLORS[selected][i : i + 2], 16)) for i in (1, 3, 5))
            fig.add_trace(
                go.Scatter(
                    x=upper,
                    y=y,
                    mode="lines",
                    line_width=0,
                    hoverinfo="skip",
                    showlegend=False,
                    legendgroup="fit_ci",
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=lower,
                    y=y,
                    mode="lines",
                    line_width=0,
                    fill="tonextx",
                    fillcolor=f"rgba({rgb},0.16)",
                    legendgroup="fit_ci",
                    name=name + " (time)",
                    hoverinfo="skip",
                )
            )
        else:
            lower, upper = fitted_survival_bounds(selected_dist, x, result.confidence)
            lower, upper = transformed_bounds(lower, upper)
            band(x, lower, upper, name, COLORS[selected], "fit_ci")
    for name, fit in result.fits.items():
        if name == selected or show_all:
            fig.add_trace(
                go.Scatter(
                    x=x,
                    y=model_values(fit.distribution, x, plot_view),
                    name=name,
                    mode="lines",
                    line=dict(
                        color=COLORS[name],
                        width=3 if name == selected else 1.5,
                        dash="solid" if name == selected else "dot",
                    ),
                )
            )
    if show_components and MODEL_SPECS[selected].compound:
        dist = result.fits[selected].distribution
        for i, color in [(1, "#8d7046"), (2, "#4e7d9b")]:
            component = Weibull_Distribution(
                alpha=getattr(dist, f"alpha_{i}"), beta=getattr(dist, f"beta_{i}")
            )
            if MODEL_SPECS[selected].compound == "Mixture":
                share = dist.proportion_1 if i == 1 else 1 - dist.proportion_1
                label = f"Population {i} ({share:.1%}; unweighted)"
            else:
                label = f"Mechanism {i} (latent lifetime)"
            fig.add_trace(
                go.Scatter(
                    x=x,
                    y=model_values(component, x, plot_view),
                    name=label,
                    mode="lines",
                    line=dict(color=color, width=1.5, dash="dot"),
                )
            )

    if probability:
        probabilities = np.array([0.001, 0.01, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 0.99, 0.999])
        ticks = np.log(-np.log1p(-probabilities))
        y_range = [float(ticks[0]) - 0.2, float(ticks[-1]) + 0.2]
        tick_settings = dict(
            tickvals=ticks,
            ticktext=[f"{p:.1%}" if p < 0.01 or p > 0.99 else f"{p:.0%}" for p in probabilities],
        )
    elif plot_view in {"Survival", "Failure probability"}:
        y_range = [0.0, 1.03]
        tick_settings = dict(tickformat=".0%", tickvals=[0, 0.2, 0.4, 0.6, 0.8, 1])
    else:
        values = np.concatenate(
            [
                np.asarray(t.y, dtype=float)
                for t in fig.data
                if not (ci_orientation == "Time" and t.legendgroup == "fit_ci")
            ]
        )
        finite_values = values[np.isfinite(values)]
        top = float(finite_values.max()) if len(finite_values) else 1.0
        y_range = [0.0, max(top, np.finfo(float).tiny) * 1.05]
        tick_settings = dict(tickformat=".3g")

    if show_points:
        failures, censored = event_times(data)
        failure_times, cdf = plotting_positions(
            failures=failures, right_censored=censored, sort=True
        )
        if supported_ci:
            points = from_survival(1 - np.asarray(cdf), plot_view)
            if probability:
                y_range[0] = min(y_range[0], float(np.min(points)) - 0.2)
                y_range[1] = max(y_range[1], float(np.max(points)) + 0.2)
            elif plot_view == "Cumulative hazard":
                y_range[1] = max(y_range[1], float(np.max(points)) * 1.05)
            fig.add_trace(
                go.Scatter(
                    x=failure_times,
                    y=points,
                    customdata=cdf,
                    mode="markers",
                    name="Failures",
                    marker=dict(size=7, color="#243f36", line=dict(color="white", width=1)),
                    hovertemplate="Failure: %{x:,.6g} "
                    + unit
                    + "<br>Rank failure probability: %{customdata:.1%}<extra></extra>",
                )
            )
        span = y_range[1] - y_range[0]
        rug = y_range[0] - span * 0.035
        y_range[0] -= span * 0.08
        for times, name, color, level in [
            (censored, "Censored", "#75839a", rug),
            (failures, "Failures", "#243f36", rug - span * 0.025),
        ]:
            if len(times) and (name == "Censored" or not supported_ci):
                fig.add_trace(
                    go.Scatter(
                        x=times,
                        y=np.full(len(times), level),
                        mode="markers",
                        name=name,
                        marker=dict(symbol="line-ns", size=10, color=color, line_width=2),
                        hovertemplate=name + ": %{x:,.6g} " + unit + "<extra></extra>",
                    )
                )

    target = float(model_values(result.fits[selected].distribution, mission, plot_view))
    if np.isfinite(target) and mission <= maximum and (not probability or mission > 0):
        fig.add_vline(x=mission, line_dash="dot", line_color="#d29b54")
        fig.add_trace(
            go.Scatter(
                x=[mission],
                y=[target],
                mode="markers",
                name="Your target time",
                marker=dict(size=11, color="#d29b54", line=dict(color="white", width=2)),
            )
        )
    titles = {
        "Survival": "Probability of surviving",
        "Failure probability": "Probability of failure",
        "Weibull probability": "Probability of failure (Weibull scale)",
        "Density": f"Probability density (1/{unit})",
        "Hazard": f"Hazard rate (1/{unit})",
        "Cumulative hazard": "Cumulative hazard",
    }
    x_ticks = {}
    if probability:
        decades = range(int(np.floor(np.log10(minimum))), int(np.ceil(np.log10(maximum))) + 1)
        multiples = [1, 2, 3, 5, 7] if len(decades) <= 4 else [1]
        times = [
            m * 10.0**d for d in decades for m in multiples if minimum <= m * 10.0**d <= maximum
        ]
        x_ticks = dict(tickvals=times, ticktext=[f"{t:,.6g}" for t in times])
    fig.update_layout(
        height=420,
        margin=dict(l=15, r=20, t=20, b=5),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Arial, sans-serif", color="#38564d"),
        legend=dict(orientation="h", y=-0.22, x=0),
        hovermode="closest" if probability else "x unified",
        xaxis=dict(
            title=f"Time ({unit})" + (" · log scale" if probability else ""),
            type="log" if probability else "linear",
            gridcolor="#e6ece8",
            zeroline=False,
            range=[np.log10(minimum), np.log10(maximum)] if probability else [0, maximum],
            **x_ticks,
        ),
        yaxis=dict(title=titles[plot_view], range=y_range, gridcolor="#e6ece8", **tick_settings),
    )
    for trace in fig.data:
        if probability:
            keep = np.asarray(trace.x, dtype=float) > 0
            trace.x, trace.y = np.asarray(trace.x)[keep], np.asarray(trace.y)[keep]
            if trace.customdata is not None:
                trace.customdata = np.asarray(trace.customdata)[keep]
        if trace.hovertemplate is None and trace.hoverinfo != "skip":
            if probability:
                # Invert the display transform for readable tooltips.
                trace.customdata = -np.expm1(-np.exp(np.asarray(trace.y)))
                value = "%{customdata:.1%}"
            else:
                value = (
                    "%{y:.1%}" if plot_view in {"Survival", "Failure probability"} else "%{y:.5g}"
                )
            trace.hovertemplate = (
                "%{x:,.6g} " + unit + "<br>" + value + "<extra>%{fullData.name}</extra>"
            )
    return fig
