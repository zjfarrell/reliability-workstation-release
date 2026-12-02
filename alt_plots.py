"""ALT charts use the same coordinates in the browser and saved reports."""

import numpy as np
import plotly.graph_objects as go
from reliability.Nonparametric import KaplanMeier
from reliability.Probability_plotting import plotting_positions

from alt import ALT_VIEWS, DUAL_VIEWS, stress_values, use_condition
from analysis import distribution_values, fitted_survival_bounds
from estimates import confidence_label
from life_data import event_times
from life_plots import finite, from_survival
from stress_units import CUSTOM, unit_label
from stress_units import stress_label as labeled_stress

COLORS = ["#087f72", "#c8803d", "#7483b3", "#b77789", "#386cb0", "#8c7621"]


def log_ticks(low, high):
    start, end = int(np.floor(np.log10(low))), int(np.ceil(np.log10(high)))
    step = max(1, int(np.ceil((end - start) / 8)))
    multiples = [1, 2, 5] if end - start <= 4 else [1]
    values = [
        m * 10.0**d
        for d in range(start, end + 1, step)
        for m in multiples
        if low <= m * 10.0**d <= high
    ]
    return dict(tickvals=values, ticktext=[f"{v:,.6g}" for v in values])


def alt_chart(result, selected, data, settings, view):
    model = result.fits[selected]
    unit, stress_unit = settings["unit"], result.stress_unit
    dual = result.stress_unit2 is not None
    use = use_condition(result, view)
    use_dist = model.distribution(use, result.confidence)
    plot_view = view.get("plot_view", ALT_VIEWS[0])
    if plot_view not in (DUAL_VIEWS if dual else ALT_VIEWS):
        raise ValueError("Choose a supported ALT plot.")
    labels = {**settings, "stress_unit": stress_unit, "stress_unit2": result.stress_unit2}
    stress_label = labeled_stress(labels)
    displayed_unit = unit_label(labels)
    displayed_unit2 = unit_label(labels, True) if dual else None
    fig = go.Figure()

    def band(x, lo, hi, name, color="#087f72"):
        rgb = ",".join(str(int(color[i : i + 2], 16)) for i in (1, 3, 5))
        fig.add_trace(
            go.Scatter(
                x=x,
                y=finite(hi),
                mode="lines",
                line_width=0,
                showlegend=False,
                hoverinfo="skip",
                legendgroup=name,
            )
        )
        fig.add_trace(
            go.Scatter(
                x=x,
                y=finite(lo),
                mode="lines",
                line_width=0,
                fill="tonexty",
                fillcolor=f"rgba({rgb},0.16)",
                name=name,
                legendgroup=name,
                hoverinfo="skip",
            )
        )

    ci = view.get("show_fitted_ci", True) and model.covariance is not None
    if plot_view == "Life heatmap":
        second_label = labeled_stress(labels, True)
        x = np.linspace(
            min(data.Stress.min(), view["use_stress"]),
            max(data.Stress.max(), view["use_stress"]),
            60,
        )
        y = np.linspace(
            min(data.Stress2.min(), view["use_stress2"]),
            max(data.Stress2.max(), view["use_stress2"]),
            60,
        )
        xx, yy = np.meshgrid(x, y)
        stresses = np.stack(
            [stress_values(xx, stress_unit), stress_values(yy, result.stress_unit2)], axis=-1
        )
        lo, median, hi = model.quantile_bounds(stresses, 0.5, result.confidence)
        if not np.isfinite(median).all() or (median <= 0).any():
            raise ValueError(
                "Predicted life exceeds the heatmap range; choose closer use conditions."
            )
        ticks = log_ticks(median.min(), median.max())
        bounds = "<br>Median CI: %{customdata[1]:,.6g}–%{customdata[2]:,.6g}" if ci else ""
        fig.add_trace(
            go.Heatmap(
                x=x,
                y=y,
                z=np.log10(median),
                customdata=np.stack([median, lo, hi], axis=-1),
                colorscale="Viridis",
                colorbar=dict(
                    title=f"Median ({unit})",
                    tickvals=np.log10(ticks["tickvals"]),
                    ticktext=ticks["ticktext"],
                ),
                hovertemplate=stress_label
                + ": %{x:,.6g}<br>"
                + second_label
                + ": %{y:,.6g}<br>Median: %{customdata[0]:,.6g} "
                + unit
                + bounds
                + "<extra></extra>",
            )
        )
        if view.get("show_points", True):
            pairs = data.groupby(["Stress", "Stress2"], sort=True).Count.sum().reset_index()
            fig.add_trace(
                go.Scatter(
                    x=pairs.Stress,
                    y=pairs.Stress2,
                    customdata=pairs.Count,
                    mode="markers",
                    name="Test conditions",
                    marker=dict(color="white", size=10, line=dict(color="#17332e", width=2)),
                    hovertemplate=stress_label
                    + ": %{x:g}<br>"
                    + second_label
                    + ": %{y:g}<br>Observations: %{customdata}<extra>Test condition</extra>",
                )
            )
        fig.add_trace(
            go.Scatter(
                x=[view["use_stress"]],
                y=[view["use_stress2"]],
                mode="markers",
                name="Use condition",
                marker=dict(
                    color="#ffb347", symbol="diamond", size=13, line=dict(color="#17332e", width=1)
                ),
            )
        )
        xpad, ypad = np.ptp(x) * 0.025, np.ptp(y) * 0.025
        xaxis = dict(title=stress_label, range=[x.min() - xpad, x.max() + xpad])
        yaxis = dict(title=second_label, range=[y.min() - ypad, y.max() + ypad])
    elif plot_view == "Life vs stress":
        low, high = (
            min(data.Stress.min(), view["use_stress"]),
            max(data.Stress.max(), view["use_stress"]),
        )
        x = np.linspace(low, high, 150)
        lo, med, hi = model.quantile_bounds(stress_values(x, stress_unit), 0.5, result.confidence)
        if not np.isfinite(med).all() or (med <= 0).any():
            raise ValueError(
                "Predicted life exceeds the plot range; choose a closer use condition."
            )
        if ci:
            band(
                x,
                np.where(lo > 0, lo, np.nan),
                np.where(hi > 0, hi, np.nan),
                f"Median {confidence_label(result.confidence)} CI",
            )
        fig.add_trace(
            go.Scatter(
                x=x,
                y=med,
                name="Fitted median life",
                mode="lines",
                line=dict(color="#087f72", width=3),
            )
        )
        if view.get("show_points", True):
            for status, color, symbol in [
                ("Failed", "#243f36", "circle"),
                ("Censored", "#75839a", "line-ns"),
            ]:
                group = data[data.Status == status]
                fig.add_trace(
                    go.Scatter(
                        x=group.Stress,
                        y=group.Time,
                        customdata=group.Count,
                        name=status,
                        mode="markers",
                        marker=dict(color=color, size=8, symbol=symbol, line_width=2),
                        hovertemplate=stress_label
                        + ": %{x:,.6g}<br>Time: %{y:,.6g} "
                        + unit
                        + "<br>Count: %{customdata}<extra>"
                        + status
                        + "</extra>",
                    )
                )
        fig.add_vline(x=view["use_stress"], line_dash="dot", line_color="#d29b54")
        fig.add_trace(
            go.Scatter(
                x=[view["use_stress"]],
                y=[float(use_dist.quantile(0.5))],
                mode="markers",
                name="Use condition",
                marker=dict(color="#d29b54", size=11),
            )
        )
        values = np.concatenate([np.asarray(t.y, dtype=float) for t in fig.data])
        values = values[np.isfinite(values) & (values > 0)]
        yrange = [np.log10(values.min()) - 0.08, np.log10(values.max()) + 0.08]
        pad = (high - low) * 0.04
        xaxis = dict(title=stress_label, type="linear", range=[low - pad, high + pad])
        yaxis = dict(
            title=f"Life ({unit}) · log scale",
            type="log",
            range=yrange,
            **log_ticks(values.min(), values.max()),
        )
    else:
        probability = plot_view == "Weibull probability by stress"
        transform = "Weibull probability" if probability else "Survival"
        maximum = max(
            float(data.Time.max()) * 1.15,
            float(use_dist.quantile(0.99)) * 1.05,
            view["mission"] * 1.1,
        )
        minimum = min(float(data.Time.min()) * 0.7, float(use_dist.quantile(0.001)))
        minimum = max(minimum, float(data.Time.min()) * 0.001)
        if not np.isfinite(maximum) or maximum <= 0:
            raise ValueError(
                "Predicted life exceeds the plot range; choose a closer use condition."
            )
        x = np.unique(
            np.r_[
                np.geomspace(minimum, maximum, 400), np.linspace(minimum, maximum, 200), data.Time
            ]
        )
        if not probability:
            x = np.r_[0.0, x]
        if ci:
            lo, hi = fitted_survival_bounds(use_dist, x, result.confidence)
            if probability:
                lo, hi = from_survival(hi, transform), from_survival(lo, transform)
            band(x, lo, hi, f"Use condition {confidence_label(result.confidence)} CI")
        for index, (stress, group) in enumerate(
            data.groupby(["Stress", "Stress2"] if dual else "Stress", sort=True)
        ):
            color = COLORS[index % len(COLORS)]
            if dual:
                label = (
                    f"{stress[0]:g}"
                    + (f" {displayed_unit}" if displayed_unit != CUSTOM else "")
                    + f" / {stress[1]:g}"
                    + (f" {displayed_unit2}" if displayed_unit2 != CUSTOM else "")
                )
                pair = [
                    float(stress_values(stress[0], stress_unit)),
                    float(stress_values(stress[1], result.stress_unit2)),
                ]
                dist = model.distribution(pair, result.confidence)
            else:
                label = f"{stress:g}" + (f" {displayed_unit}" if displayed_unit != CUSTOM else "")
                dist = model.distribution(
                    float(stress_values(stress, stress_unit)), result.confidence
                )
            y = from_survival(distribution_values(dist, x), transform)
            fig.add_trace(
                go.Scatter(x=x, y=y, name=label, mode="lines", line=dict(color=color, width=1.8))
            )
            failures, censored = event_times(group)
            if view.get("show_points", True):
                times, p = plotting_positions(failures=failures, right_censored=censored, sort=True)
                fig.add_trace(
                    go.Scatter(
                        x=times,
                        y=from_survival(1 - np.asarray(p), transform),
                        customdata=p,
                        name="Failures" if index == 0 else label + " failures",
                        showlegend=index == 0,
                        mode="markers",
                        marker=dict(color=color, size=6),
                        hovertemplate="%{x:,.6g} "
                        + unit
                        + "<br>Failure rank: %{customdata:.1%}<extra>"
                        + label
                        + "</extra>",
                    )
                )
                if len(censored):
                    fig.add_trace(
                        go.Scatter(
                            x=censored,
                            y=np.full(len(censored), -7.15 if probability else -0.04),
                            name="Censored" if index == 0 else label + " censored",
                            showlegend=index == 0,
                            mode="markers",
                            marker=dict(color=color, symbol="line-ns", size=9, line_width=2),
                        )
                    )
            if view.get("show_km") or view.get("show_km_ci"):
                km = KaplanMeier(
                    failures=failures,
                    right_censored=censored,
                    CI=result.confidence,
                    show_plot=False,
                    print_results=False,
                )
                keep = (
                    np.asarray(km.xvals) > 0 if probability else np.ones(len(km.xvals), dtype=bool)
                )
                if view.get("show_km_ci"):
                    lo, hi = (
                        (km.SF_lower, km.SF_upper)
                        if not probability
                        else (
                            from_survival(km.SF_upper, transform),
                            from_survival(km.SF_lower, transform),
                        )
                    )
                    band(
                        np.asarray(km.xvals)[keep],
                        np.asarray(lo)[keep],
                        np.asarray(hi)[keep],
                        label + " KM CI",
                        color,
                    )
                if view.get("show_km"):
                    fig.add_trace(
                        go.Scatter(
                            x=np.asarray(km.xvals)[keep],
                            y=from_survival(km.SF, transform)[keep],
                            name=label + " Kaplan–Meier",
                            mode="lines",
                            line=dict(color=color, width=1.5, dash="dot"),
                        )
                    )
        fig.add_trace(
            go.Scatter(
                x=x,
                y=from_survival(distribution_values(use_dist, x), transform),
                name="Use condition",
                mode="lines",
                line=dict(color="#17332e", width=3, dash="dash"),
            )
        )
        if view["mission"] > 0 or not probability:
            target = float(from_survival(distribution_values(use_dist, view["mission"]), transform))
            if np.isfinite(target):
                fig.add_vline(x=view["mission"], line_dash="dot", line_color="#d29b54")
                fig.add_trace(
                    go.Scatter(
                        x=[view["mission"]],
                        y=[target],
                        mode="markers",
                        name="Target time",
                        marker=dict(color="#d29b54", size=10),
                    )
                )
        if probability:
            p = np.array([0.001, 0.01, 0.05, 0.1, 0.2, 0.5, 0.8, 0.9, 0.99, 0.999])
            ticks = np.log(-np.log1p(-p))
            xaxis = dict(
                title=f"Time ({unit}) · log scale",
                type="log",
                range=[np.log10(minimum), np.log10(maximum)],
                **log_ticks(minimum, maximum),
            )
            yaxis = dict(
                title="Failure probability (Weibull scale)",
                range=[-7.4, 2.2],
                tickvals=ticks,
                ticktext=[f"{v:g}%" for v in p * 100],
            )
        else:
            xaxis = dict(title=f"Time ({unit})", range=[0, maximum])
            yaxis = dict(
                title="Probability of surviving",
                range=[-0.08, 1.03],
                tickformat=".0%",
                tickvals=[0, 0.2, 0.4, 0.6, 0.8, 1],
            )
    fig.update_layout(
        height=480,
        margin=dict(l=15, r=20, t=20, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Arial, sans-serif", color="#38564d"),
        legend=dict(orientation="h", y=-0.23, x=0),
        xaxis={**xaxis, "gridcolor": "#e6ece8", "zeroline": False},
        yaxis={**yaxis, "gridcolor": "#e6ece8"},
    )
    return fig
