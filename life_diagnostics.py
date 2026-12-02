"""Family probability scales, KM-mass histograms, and censored likelihood slices."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import stats

from life_data import event_times, with_counts
from models import MODEL_SPECS

VIEWS = ["Distribution probability", "Censor-aware histogram", "Likelihood contours"]
DEFAULTS = {
    "histogram_bins": 12,
    "contour_span": 1.0,
    "gof_design": "Not specified",
    "gof_replicates": 199,
    "gof_seed": 1729,
    "gof_result": None,
}
NOTES = [
    "Distribution probability plots use censor-adjusted ranks and the selected family probability scale. Shifted models subtract the fitted threshold. Gamma and Beta scales depend on fitted shape parameters. Curves on a selected family scale need not be straight for other families. Minimum Gumbel convention is used.",
    "Histogram bars use Kaplan-Meier failure-mass increments divided by bin width, not a histogram of censored times as failures or a failure-only density renormalized to one. Failures precede censor removals at tied times. Unresolved tail mass is retained and reported; censor marks are a separate rug. Bin heights depend on bin choice and are descriptive, not a density confidence band.",
    "Likelihood plots evaluate sum(log PDF) for failures plus sum(log survival) for right-censored observations, with Count weights. Contours are drops in log likelihood from the best value on the displayed grid or fitted point; they are not confidence regions. Shifted-model slices hold the threshold fixed and are not profile likelihoods. One-parameter Exponential uses a likelihood curve. Fixed-parameter slices must not be interpreted as uncertainty in a fixed parameter.",
]


def frozen(name, params):
    family = MODEL_SPECS[name].family
    p = params
    g = p.get("gamma", 0.0)
    if family == "Weibull":
        return stats.weibull_min(p["beta"], loc=g, scale=p["alpha"])
    if family == "Lognormal":
        return stats.lognorm(p["sigma"], loc=g, scale=np.exp(p["mu"]))
    if family == "Exponential":
        return stats.expon(loc=g, scale=1 / p["Lambda"])
    if family == "Gamma":
        return stats.gamma(p["beta"], loc=g, scale=p["alpha"])
    if family == "Loglogistic":
        return stats.fisk(p["beta"], loc=g, scale=p["alpha"])
    if family == "Normal":
        return stats.norm(loc=p["mu"], scale=p["sigma"])
    if family == "Gumbel":
        return stats.gumbel_l(loc=p["mu"], scale=p["sigma"])
    if family == "Beta":
        return stats.beta(p["alpha"], p["beta"])
    raise ValueError("Unsupported family.")


def parameters(name, dist):
    return {
        k: float(getattr(dist, k))
        for k in MODEL_SPECS[name].parameters
        if not k.endswith("_SE") and not k.startswith("Cov_") and hasattr(dist, k)
    }


def probability_coordinates(name, dist, t, p):
    family = MODEL_SPECS[name].family
    shift = getattr(dist, "gamma", 0.0) if MODEL_SPECS[name].shifted else 0.0
    x = np.asarray(t, dtype=float) - shift
    p = np.asarray(p, dtype=float)
    with np.errstate(all="ignore"):
        if family in {"Weibull", "Lognormal", "Loglogistic"}:
            x = np.log(x)
        if family in {"Weibull", "Gumbel"}:
            y = np.log(-np.log1p(-p))
        elif family == "Exponential":
            y = -np.log1p(-p)
        elif family in {"Normal", "Lognormal"}:
            y = stats.norm.ppf(p)
        elif family == "Loglogistic":
            y = np.log(p / (1 - p))
        elif family == "Gamma":
            y = stats.gamma.ppf(p, dist.beta)
        else:
            y = stats.beta.ppf(p, dist.alpha, dist.beta)
    return x, y


def probability_chart(
    result, name, data, unit, show_all=False, show_points=True, show_fitted_ci=True
):
    from analysis import distribution_values, fitted_survival_bounds

    spec = MODEL_SPECS[name]
    dist = result.fits[name].distribution
    if spec.compound or spec.adjustment:
        return unavailable("Choose a standard distribution for a family probability scale.")
    from reliability.Probability_plotting import plotting_positions

    f, c = event_times(data)
    t, p = plotting_positions(failures=f, right_censored=c, sort=True)
    x, y = probability_coordinates(name, dist, t, p)
    valid = np.isfinite(x) & np.isfinite(y)
    fig = go.Figure()
    if show_points:
        fig.add_trace(
            go.Scatter(
                x=x[valid],
                y=y[valid],
                mode="markers",
                name="Failure ranks",
                customdata=np.asarray(t)[valid],
                hovertemplate="Time: %{customdata:.6g}<extra>Failure ranks</extra>",
                marker=dict(color="#607589", size=7),
            )
        )
    q = np.linspace(0.005, 0.995, 250)
    times = np.asarray(dist.quantile(q))
    xx, _yy = probability_coordinates(name, dist, times, q)
    for other, fit in result.fits.items():
        if other != name and not show_all:
            continue
        prob = distribution_values(fit.distribution, times, "CDF")
        _, curve = probability_coordinates(name, dist, times, prob)
        mask = np.isfinite(xx) & np.isfinite(curve)
        fig.add_trace(
            go.Scatter(
                x=xx[mask],
                y=curve[mask],
                mode="lines",
                name=other,
                line=dict(color=MODEL_SPECS[other].color, width=3 if other == name else 1.5),
            )
        )
    if show_fitted_ci and spec.curve_ci:
        lo, hi = fitted_survival_bounds(dist, times, result.confidence)
        _, lower = probability_coordinates(name, dist, times, 1 - hi)
        _, upper = probability_coordinates(name, dist, times, 1 - lo)
        mask = np.isfinite(xx) & np.isfinite(lower) & np.isfinite(upper)
        fig.add_trace(
            go.Scatter(
                x=xx[mask], y=lower[mask], mode="lines", line=dict(width=0), showlegend=False
            )
        )
        fig.add_trace(
            go.Scatter(
                x=xx[mask],
                y=upper[mask],
                mode="lines",
                line=dict(width=0),
                fill="tonexty",
                fillcolor="rgba(8,127,114,.16)",
                name=f"Fitted {result.confidence:.0%} CI",
            )
        )
    ticks = np.array([0.001, 0.01, 0.05, 0.1, 0.2, 0.5, 0.8, 0.9, 0.95, 0.99, 0.999])
    _, tickvals = probability_coordinates(name, dist, np.ones(len(ticks)), ticks)
    logx = spec.family in {"Weibull", "Lognormal", "Loglogistic"}
    shift = getattr(dist, "gamma", 0.0) if spec.shifted else 0.0
    fig.update_layout(
        template="plotly_white",
        height=460,
        xaxis_title=(
            "ln(Time − threshold)"
            if logx and shift
            else "ln(Time)"
            if logx
            else "Time − threshold"
            if shift
            else "Time"
        )
        + " · "
        + unit,
        yaxis=dict(
            title=spec.family + " failure probability",
            tickvals=tickvals,
            ticktext=[f"{v:.1%}" for v in ticks],
        ),
        legend=dict(orientation="h", y=-0.25),
    )
    if (~valid).any():
        fig.add_annotation(
            text=f"{(~valid).sum()} points outside finite scale omitted",
            xref="paper",
            yref="paper",
            x=0,
            y=1,
            showarrow=False,
        )
    return fig


def histogram_table(data, bins=12):
    if isinstance(bins, bool) or int(bins) != bins or not 3 <= bins <= 60:
        raise ValueError("Use 3 to 60 histogram bins.")
    d = with_counts(data)
    n = int(d.Count.sum())
    risk = n
    survival = 1.0
    times = []
    mass = []
    for t, g in d.groupby("Time", sort=True):
        failures = int(g.loc[g.Status == "Failed", "Count"].sum())
        removed = int(g.Count.sum())
        weight = survival * failures / risk
        if failures:
            times.append(float(t))
            mass.append(weight)
        survival -= weight
        risk -= removed
    edges = np.linspace(0, float(d.Time.max()), int(bins) + 1)
    values, _ = np.histogram(times, bins=edges, weights=mass)
    return pd.DataFrame(
        {
            "Bin start": edges[:-1],
            "Bin end": edges[1:],
            "KM failure mass": values,
            "KM density": values / np.diff(edges),
        }
    ), float(max(0, survival))


def histogram_chart(result, name, data, unit, bins=12, show_all=False):
    from analysis import distribution_values

    tab, tail = histogram_table(data, bins)
    x = (tab["Bin start"] + tab["Bin end"]) / 2
    width = tab["Bin end"] - tab["Bin start"]
    fig = go.Figure(
        go.Bar(
            x=x.to_numpy(),
            y=tab["KM density"].to_numpy(),
            width=width.to_numpy(),
            name="KM failure mass / bin width",
            marker_color="#91b9ac",
            opacity=0.7,
        )
    )
    t = np.linspace(max(float(data.Time.max()) * 1e-6, 1e-12), float(data.Time.max()), 400)
    for other, fit in result.fits.items():
        if other == name or show_all:
            y = distribution_values(fit.distribution, t, "PDF")
            y = np.where(np.isfinite(y), y, np.nan)
            fig.add_trace(
                go.Scatter(
                    x=t, y=y, mode="lines", name=other, line=dict(color=MODEL_SPECS[other].color)
                )
            )
    _, c = event_times(data)
    if len(c):
        fig.add_trace(
            go.Scatter(
                x=c,
                y=np.zeros(len(c)),
                mode="markers",
                marker=dict(symbol="line-ns", size=12, color="#be7539", line_width=2),
                name="Censored times (rug)",
                cliponaxis=False,
            )
        )
    fig.add_annotation(
        text=f"Unresolved tail mass: {tail:.1%}",
        xref="paper",
        yref="paper",
        x=1,
        y=1,
        showarrow=False,
    )
    fig.update_layout(
        template="plotly_white",
        height=460,
        barmode="overlay",
        xaxis_title=f"Time ({unit})",
        yaxis_title="Estimated failure density",
        legend=dict(orientation="h", y=-0.25),
    )
    if (data.Time == 0).any():
        fig.add_annotation(
            text="Zero-time mass included in first bin; fitted PDF excludes any atom",
            xref="paper",
            yref="paper",
            x=1,
            y=0.91,
            showarrow=False,
        )
    return fig


def loglikelihood(name, params, data):
    d = with_counts(data)
    dist = frozen(name, params)
    t = d.Time.to_numpy()
    count = d.Count.to_numpy()
    failed = d.Status.eq("Failed").to_numpy()
    with np.errstate(all="ignore"):
        values = np.empty(len(d))
        values[failed] = dist.logpdf(t[failed])
        values[~failed] = dist.logsf(t[~failed])
    return float(np.dot(count, values))


def likelihood_surface(result, name, data, span=1.0):
    spec = MODEL_SPECS[name]
    if spec.compound or spec.adjustment:
        raise ValueError("Likelihood slices support the standard distribution models.")
    if not 0.25 <= span <= 3:
        raise ValueError("Likelihood span must be 0.25 to 3.")
    dist = result.fits[name].distribution
    p = parameters(name, dist)
    keys = (
        ["Lambda"]
        if spec.family == "Exponential"
        else ["mu", "sigma"]
        if spec.family in {"Normal", "Gumbel", "Lognormal"}
        else ["alpha", "beta"]
    )
    keys = [k for k in keys if getattr(dist, k + "_SE", None) != 0]
    if not keys:
        raise ValueError("All plotted parameters are fixed; no likelihood slice is available.")
    grids = []
    for key in keys:
        value = p[key]
        se = float(getattr(dist, key + "_SE", np.nan))
        if key == "mu":
            radius = 3 * se if np.isfinite(se) and se > 0 else p["sigma"]
            grid = np.linspace(value - radius * span, value + radius * span, 45)
        else:
            radius = min(2.0, max(0.15, 3 * se / value)) if np.isfinite(se) and se > 0 else 1.0
            grid = value * np.exp(np.linspace(-radius * span, radius * span, 45))
        grid[len(grid) // 2] = value
        grids.append(grid)
    xx, yy = np.meshgrid(grids[0], grids[1] if len(grids) > 1 else [0.0])
    flat_x = xx.ravel()
    flat_y = yy.ravel()
    values = np.empty(len(flat_x))
    d = with_counts(data)
    t = d.Time.to_numpy()
    weights = d.Count.to_numpy()
    failed = d.Status.eq("Failed").to_numpy()
    for start in range(0, len(values), 64):
        end = min(start + 64, len(values))
        q = {**p, keys[0]: flat_x[start:end]}
        if len(keys) > 1:
            q[keys[1]] = flat_y[start:end]
        dist_grid = frozen(name, q)
        with np.errstate(all="ignore"):
            lf = dist_grid.logpdf(t[failed, None])
            lc = dist_grid.logsf(t[~failed, None])
            values[start:end] = weights[failed] @ lf + weights[~failed] @ lc
    z = values.reshape(xx.shape)
    finite = np.isfinite(z)
    if not finite.any():
        raise ValueError("Likelihood is not finite over this parameter range.")
    base = max(float(z[finite].max()), loglikelihood(name, p, data))
    drop = np.where(finite, base - z, np.nan)
    return keys, grids, drop, p


def likelihood_chart(result, name, data, span=1.0):
    try:
        keys, grids, drop, p = likelihood_surface(result, name, data, span)
    except ValueError as exc:
        return unavailable(str(exc))
    fig = go.Figure()
    if len(keys) == 1:
        fig.add_trace(go.Scatter(x=grids[0], y=drop[0], mode="lines", name="Log-likelihood drop"))
        fig.add_trace(
            go.Scatter(
                x=[p[keys[0]]],
                y=[drop[0, len(grids[0]) // 2]],
                mode="markers",
                name="Fitted parameter",
            )
        )
        ylabel = "Log-likelihood drop"
    else:
        fig.add_trace(
            go.Contour(
                x=grids[0],
                y=grids[1],
                z=drop,
                contours=dict(start=0.5, end=8, size=1.5, showlabels=True, coloring="lines"),
                colorbar=dict(title="Log L drop"),
                colorscale="Viridis",
                name="Likelihood",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=[p[keys[0]]],
                y=[p[keys[1]]],
                mode="markers",
                marker=dict(color="#be7539", size=10, symbol="x"),
                name="Fitted parameters",
            )
        )
        ylabel = keys[1]
    fig.update_layout(
        template="plotly_white",
        height=460,
        xaxis_title=keys[0],
        yaxis_title=ylabel,
        legend=dict(orientation="h", y=-0.2),
    )
    fig.add_annotation(
        text="Relative likelihood slice · not confidence regions"
        + (" · threshold held fixed" if MODEL_SPECS[name].shifted else ""),
        xref="paper",
        yref="paper",
        x=0,
        y=1.1,
        showarrow=False,
    )
    return fig


def unavailable(message):
    fig = go.Figure()
    fig.add_annotation(text=message, xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
    fig.update_layout(template="plotly_white", height=460)
    return fig
