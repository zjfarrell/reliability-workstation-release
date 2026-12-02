"""Q–Q and P–P comparisons, with explicit empirical or model references."""

import numpy as np
import plotly.graph_objects as go
from reliability.Probability_plotting import plotting_positions

from analysis import distribution_values
from life_data import event_times
from models import MODEL_SPECS

DIAGNOSTIC_VIEWS = ["Q–Q", "P–P"]


def diagnostic_chart(result, selected, data, unit, view, reference="Observed data", show_all=False):
    if reference != "Observed data" and reference not in result.fits:
        raise ValueError("Choose an available fitted model or observed data as the reference.")
    empirical = reference == "Observed data"
    if empirical:
        failures, censored = event_times(data)
        times, probabilities = plotting_positions(
            failures=failures, right_censored=censored, sort=True
        )
    else:
        probabilities = np.linspace(0.001, 0.999, 201)
        reference_dist = result.fits[reference].distribution
        times = np.asarray(reference_dist.quantile(probabilities))
        valid = np.isfinite(times)
        times, probabilities = times[valid], probabilities[valid]
        if view == "P–P" and len(times):
            # At a zero-time atom F(Q(p)) != p. Compare the actual CDFs at
            # common finite times, so a distribution compared to itself agrees.
            probabilities = distribution_values(reference_dist, times, "CDF")
    times, probabilities = np.asarray(times), np.asarray(probabilities)
    x = times if view == "Q–Q" else probabilities
    fig = go.Figure()
    for name, fit in result.fits.items():
        if name != selected and not show_all:
            continue
        if view == "Q–Q":
            y = fit.distribution.quantile(probabilities)
        else:
            # Normal/Gumbel references can have negative quantiles. Lifetime
            # families with nonnegative support have zero CDF there.
            values = (
                times
                if fit.distribution.name in {"Normal", "Gumbel", "Beta", "DSZI"}
                else np.maximum(times, 0)
            )
            y = (
                distribution_values(fit.distribution, values, "CDF")
                if len(values)
                else np.array([])
            )
        valid = np.isfinite(x) & np.isfinite(y)
        fig.add_trace(
            go.Scatter(
                x=x[valid],
                y=np.asarray(y)[valid],
                name=name,
                mode="markers" if empirical else "lines",
                marker=dict(color=MODEL_SPECS[name].color, size=7),
                line=dict(color=MODEL_SPECS[name].color, width=3 if name == selected else 1.5),
                hovertemplate=(
                    "Reference: %{x:.4g}<br>Fitted: %{y:.4g}<extra>%{fullData.name}</extra>"
                ),
            )
        )
    if view == "P–P":
        extent = [0, 1]
        axes = dict(range=extent, tickformat=".0%")
        xlabel = (
            "Observed failure probability (adjusted ranks)"
            if empirical
            else f"{reference} failure probability"
        )
        ylabel = "Fitted failure probability"
    else:
        coordinates = np.concatenate([np.concatenate([t.x, t.y]) for t in fig.data])
        low, high = (
            (float(coordinates.min()), float(coordinates.max())) if len(coordinates) else (0.0, 1.0)
        )
        padding = max(high - low, abs(high), 1e-9) * 0.04
        extent = [low - padding, high + padding]
        axes = dict(range=extent)
        xlabel = (
            f"Observed failure time ({unit})" if empirical else f"{reference} quantile ({unit})"
        )
        ylabel = f"Fitted quantile ({unit})"
    fig.add_trace(
        go.Scatter(
            x=extent,
            y=extent,
            name="Agreement (y = x)",
            mode="lines",
            line=dict(color="#75839a", width=1.5, dash="dot"),
            hoverinfo="skip",
        )
    )
    fig.update_layout(
        height=420,
        template="plotly_white",
        margin=dict(l=20, r=20, t=20, b=20),
        xaxis=dict(title=xlabel, **axes),
        yaxis=dict(title=ylabel, **axes),
        legend=dict(orientation="h", y=-0.23, x=0),
        hovermode="closest",
    )
    if any(
        MODEL_SPECS[name].adjustment for name in result.fits if name == selected or show_all
    ) or (not empirical and MODEL_SPECS[reference].adjustment):
        fig.add_annotation(
            text="Finite quantiles only; zero-time atoms included",
            x=1,
            y=1,
            xref="paper",
            yref="paper",
            xanchor="right",
            showarrow=False,
        )
    return fig
