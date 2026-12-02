"""Censored Weibull regression for thermal-cycle acceleration laws."""

import hashlib
import json
import warnings

import autograd.numpy as anp
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from autograd import grad, hessian
from scipy.optimize import minimize
from scipy.stats import norm

from life_data import validated_counts
from stress_units import convert_stress

COLUMNS = ["Cycles", "Status", "Minimum", "Maximum", "Frequency", "Count"]
SETTINGS = {"thermal_fits": {}, "thermal_fit_confidence": 95.0}
NOTES = [
    "Thermal fits use censored Weibull maximum likelihood: a common shape beta across test conditions and characteristic cycle life eta = A (delta T)^(-n), or eta = A (delta T)^(-n) f^m exp[Ea/(k Tmax)]. Runouts are right-censored, not failures. Coefficients are unconstrained signed estimates; negative n, m or Ea require physical review.",
    "Coefficient intervals use the inverse observed likelihood Hessian. Positive scale/shape and life intervals use log transforms; life percentiles and AF intervals propagate full parameter covariance. These are pointwise asymptotic intervals, not individual-unit prediction bands or model-selection uncertainty. Small samples or near-confounded conditions can give unstable estimates.",
    "Fitted reference and projected life are Weibull characteristic life (63.2% failed), not MTTF, median or demonstrated survival. Mission profiles use the fitted characteristic life as their damage endpoint; mission damage and life remain point estimates and are not failure probabilities. Missions do not propagate fitted uncertainty.",
    "Diagnostic points show actual failure cycles and runout limits versus predicted median cycles at each observation condition. They are not empirical medians. Testing assumptions include independent units, non-informative censoring, one mechanism and common Weibull shape. Extrapolation outside the test-condition region is flagged.",
    "Censored Weibull estimation: https://www.itl.nist.gov/div898/handbook/apr/section4/apr413.htm. Thermal model signs follow the existing Coffin-Manson/Norris-Landzberg equations. Synthetic examples are illustrative test data, not material evidence.",
]


def key(s, prefix):
    return s["mechanism"] + "|" + prefix


def bank(s, prefix):
    return s.get("thermal_fits", {}).get(
        key(s, prefix), {"source": "Specified coefficients", "rows": []}
    )


def signature(rows, model, confidence):
    return hashlib.sha256(
        json.dumps([rows, model, float(confidence)], sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def active_fit(s, prefix):
    b = bank(s, prefix)
    if b["source"] != "Fit from data":
        return None
    f = b.get("fit")
    if not f or f["signature"] != signature(b["rows"], s["mechanism"], s["thermal_fit_confidence"]):
        raise ValueError(
            "Thermal data or confidence changed. Select Fit thermal model to update results."
        )
    return f


def frame(rows, unit="K", to_display=True):
    df = pd.DataFrame(rows, columns=COLUMNS)
    for c in ["Minimum", "Maximum"]:
        df[c] = convert_stress(
            pd.to_numeric(df[c], errors="coerce"),
            "K" if to_display else unit,
            unit if to_display else "K",
        )
    return df


def validate(rows, model):
    d = pd.DataFrame(rows)
    if not set(COLUMNS[:-1]).issubset(d.columns) or d.empty:
        raise ValueError(
            "Enter cycles, outcome, minimum/maximum temperature and frequency for each test."
        )
    if "Count" not in d:
        d["Count"] = 1
    for c in ["Cycles", "Minimum", "Maximum", "Frequency"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
        if not np.isfinite(d[c]).all() or (d[c] <= 0).any():
            raise ValueError(c + " must be positive and finite (stored temperatures are K).")
    if (d.Maximum <= d.Minimum).any():
        raise ValueError("Maximum temperature must exceed minimum in every test.")
    d["Status"] = (
        d.Status.astype(str)
        .str.strip()
        .str.lower()
        .map(
            {
                "failure": "Failed",
                "failed": "Failed",
                "1": "Failed",
                "1.0": "Failed",
                "runout": "Censored",
                "censored": "Censored",
                "0": "Censored",
                "0.0": "Censored",
            }
        )
    )
    if d.Status.isna().any():
        raise ValueError("Use Failed or Censored (runout) for every outcome.")
    d["Count"] = validated_counts(d)
    x = features(d, model)
    spread = np.std(x, axis=0)
    if np.any(spread < 1e-10):
        raise ValueError(
            "Vary temperature range"
            + (", frequency and maximum temperature" if x.shape[1] == 3 else "")
            + " to identify the coefficients."
        )
    z = np.column_stack([np.ones(len(x)), (x - x.mean(axis=0)) / spread])
    if np.linalg.matrix_rank(z) < z.shape[1] or np.linalg.cond(z) > 1e6:
        raise ValueError(
            "Test conditions are confounded; use independently varied conditions to identify the coefficients."
        )
    failed = d[d.Status == "Failed"]
    if (
        len(failed[["Cycles", "Minimum", "Maximum", "Frequency"]].drop_duplicates())
        < z.shape[1] + 1
    ):
        raise ValueError(
            "Include at least "
            + str(z.shape[1] + 1)
            + " distinct failure observations to estimate coefficients and lifetime spread."
        )
    if not (failed.groupby(["Minimum", "Maximum", "Frequency"]).Cycles.nunique() >= 2).any():
        raise ValueError(
            "Include different failure cycle counts at one condition to estimate lifetime spread."
        )
    return d[COLUMNS].reset_index(drop=True)


def features(d, model):
    values = [-np.log(np.asarray(d["Maximum"]) - np.asarray(d["Minimum"]))]
    if model == "Norris–Landzberg":
        values.extend([np.log(np.asarray(d["Frequency"])), 1000 / np.asarray(d["Maximum"])])
    return np.column_stack(values)


def objective(theta, z, logt, event, count):
    beta = anp.exp(theta[-1])
    logeta = anp.dot(z, theta[:-1])
    v = logt - logeta
    return anp.sum(count * (anp.exp(beta * v) - event * (theta[-1] - logt + beta * v)))


def fit(rows, model, confidence=95.0):
    from mechanism_models import KB

    if model not in ["Thermal Coffin–Manson", "Norris–Landzberg"]:
        raise ValueError("Choose a thermal model.")
    if not 0 < float(confidence) < 100:
        raise ValueError("Confidence must be between 0 and 100.")
    d = validate(rows, model)
    x = features(d, model)
    center = x.mean(axis=0)
    scale = x.std(axis=0)
    z = np.column_stack([np.ones(len(x)), (x - center) / scale])
    logt = np.log(d.Cycles.to_numpy())
    event = (d.Status == "Failed").to_numpy().astype(float)
    count = d.Count.to_numpy()
    theta, beta, cov, notices, loglik = solve_regression(z, logt, event, count)
    crit = norm.ppf((1 + confidence / 100) / 2)
    params = []
    coefficients = theta[1:-1] / scale
    physical = {
        "n": float(coefficients[0]),
        "m": float(coefficients[1]) if len(coefficients) == 3 else 0.0,
        "ea": float(coefficients[2] * 1000 * KB) if len(coefficients) == 3 else 0.0,
    }
    specs = [("Temperature-range exponent n", 1, 1 / scale[0])]
    if len(coefficients) == 3:
        specs.extend(
            [
                ("Frequency exponent m", 2, 1 / scale[1]),
                ("Activation energy Ea (eV)", 3, 1000 * KB / scale[2]),
            ]
        )
    for name, i, mult in specs:
        point = float(theta[i] * mult)
        se = float(np.sqrt(cov[i, i]) * abs(mult)) if cov is not None else None
        params.append(
            {
                "Parameter": name,
                "Estimate": point,
                "Standard error": se,
                "Lower CI": point - crit * se if se is not None else None,
                "Upper CI": point + crit * se if se is not None else None,
            }
        )
    for name, i in [
        ("Weibull shape beta", len(theta) - 1),
        ("Characteristic life at centered predictors (cycles)", 0),
    ]:
        point = float(np.exp(theta[i]))
        se = float(np.sqrt(cov[i, i])) if cov is not None else None
        params.append(
            {
                "Parameter": name,
                "Estimate": point,
                "Standard error": point * se if se is not None else None,
                "Lower CI": float(np.exp(theta[i] - crit * se))
                if se is not None and abs(theta[i] - crit * se) < 690
                else None,
                "Upper CI": float(np.exp(theta[i] + crit * se))
                if se is not None and abs(theta[i] + crit * se) < 690
                else None,
            }
        )
    if any(v < 0 for v in physical.values()):
        notices.append(
            "A fitted acceleration coefficient is negative. Review the mechanism and test design before extrapolating."
        )
    payload = {
        "model": model,
        "signature": signature(rows, model, confidence),
        "confidence": float(confidence),
        "theta": theta.tolist(),
        "center": center.tolist(),
        "scale": scale.tolist(),
        "covariance": cov.tolist() if cov is not None else None,
        "coefficients": physical,
        "parameters": params,
        "rows": json.loads(d.to_json(orient="records")),
        "beta": beta,
        "loglik": loglik,
        "bic": float(len(theta) * np.log(count.sum()) - 2 * loglik),
        "failures": int(np.sum(event * count)),
        "runouts": int(np.sum((1 - event) * count)),
        "notices": notices,
    }
    # Verify serializability before a fit becomes a persisted result.
    json.dumps(payload, allow_nan=False)
    return payload


def design_vector(f, minimum, maximum, frequency):
    data = {
        "Minimum": np.atleast_1d(minimum),
        "Maximum": np.atleast_1d(maximum),
        "Frequency": np.atleast_1d(frequency),
    }
    x = features(data, f["model"])
    return np.column_stack([np.ones(len(x)), (x - np.array(f["center"])) / np.array(f["scale"])])


def log_prediction(f, z, q=None):
    theta = np.array(f["theta"])
    value = np.asarray(z) @ theta[:-1]
    g = np.column_stack([z, np.zeros(len(z))])
    if q is not None:
        shift = np.log(-np.log1p(-q)) / f["beta"]
        value = value + shift
        g[:, -1] = -shift
    return value, g


def interval(f, value, g):
    if f["covariance"] is None:
        return None, None
    var = np.einsum("...i,ij,...j->...", g, np.array(f["covariance"]), g)
    width = norm.ppf((1 + f["confidence"] / 100) / 2) * np.sqrt(np.maximum(var, 0))
    lo = np.asarray(value) - width
    hi = np.asarray(value) + width
    return np.where(np.abs(lo) < 690, np.exp(np.clip(lo, -690, 690)), np.nan), np.where(
        np.abs(hi) < 690, np.exp(np.clip(hi, -690, 690)), np.nan
    )


def prediction(f, minimum, maximum, frequency, q=None):
    from mechanism_models import checked_exp

    z = design_vector(f, minimum, maximum, frequency)
    value, g = log_prediction(f, z, q)
    lo, hi = interval(f, value, g)
    return (
        checked_exp(float(value[0]), "Fitted life"),
        float(lo[0]) if lo is not None and np.isfinite(lo[0]) else None,
        float(hi[0]) if hi is not None and np.isfinite(hi[0]) else None,
    )


def predictions(f, p):
    rows = []
    for side in ["use", "test"]:
        for label, q in [("Characteristic life", None), ("B10", 0.1), ("Median (B50)", 0.5)]:
            value, lo, hi = prediction(
                f, p[side + "_min_k"], p[side + "_max_k"], p[side + "_frequency"], q
            )
            rows.append(
                {
                    "Conditions": side.title(),
                    "Life statistic": label,
                    "Cycles": value,
                    "Lower CI": lo,
                    "Upper CI": hi,
                }
            )
    return rows


def extrapolates(f, p):
    from scipy.spatial import Delaunay, QhullError

    x = features(pd.DataFrame(f["rows"]), f["model"])
    u = features(
        {
            "Minimum": [p["use_min_k"]],
            "Maximum": [p["use_max_k"]],
            "Frequency": [p["use_frequency"]],
        },
        f["model"],
    )[0]
    if x.shape[1] == 1:
        return bool(u[0] < x[:, 0].min() or u[0] > x[:, 0].max())
    try:
        return bool(
            Delaunay((x - np.array(f["center"])) / np.array(f["scale"])).find_simplex(
                (u - np.array(f["center"])) / np.array(f["scale"]), tol=1e-9
            )
            < 0
        )
    except QhullError:
        return True


def diagnostic(r, selected, show_comparison, show_points=True):
    fig = go.Figure()
    values = []
    for d in r.designs:
        f = d.get("fit")
        if f is None or (not show_comparison and d["label"] != selected):
            continue
        data = pd.DataFrame(f["rows"])
        z = design_vector(f, data.Minimum, data.Maximum, data.Frequency)
        pred = np.exp(log_prediction(f, z, 0.5)[0])
        values.extend(pred)
        values.extend(data.Cycles)
        if show_points:
            for status, symbol in [("Failed", "circle"), ("Censored", "triangle-right")]:
                mask = data.Status == status
                fig.add_trace(
                    go.Scatter(
                        x=pred[mask],
                        y=data.Cycles[mask].to_numpy(),
                        mode="markers",
                        name=d["label"] + " · " + ("Failures" if status == "Failed" else "Runouts"),
                        marker=dict(
                            color="#276b9a" if d["label"] == "Design A" else "#be7539",
                            symbol=symbol,
                            size=7,
                        ),
                        text=["Count " + str(v) for v in data.Count[mask]],
                    )
                )
    if not values:
        raise ValueError("Fit the displayed design to show observed versus predicted cycles.")
    low = min(values) * 0.8
    high = max(values) * 1.2
    fig.add_trace(
        go.Scatter(
            x=np.array([low, high]),
            y=np.array([low, high]),
            mode="lines",
            name="Observed = predicted median",
            line=dict(color="#707070", dash="dash"),
        )
    )
    fig.update_layout(
        template="plotly_white",
        height=470,
        legend=dict(orientation="h", y=-0.25),
        xaxis=dict(
            title="Predicted median cycles", type="log", range=np.log10([low, high]).tolist()
        ),
        yaxis=dict(
            title="Observed failure / runout cycles",
            type="log",
            range=np.log10([low, high]).tolist(),
        ),
    )
    return fig


def example(model, prefix="a"):
    rng = np.random.default_rng(917 if prefix == "a" else 918)
    rows = []
    configs = [
        (lo, hi, f)
        for lo, hi in [(20, 70), (-20, 80), (0, 125)]
        for f in ([0.5, 2.0] if model == "Norris–Landzberg" else [1.0])
    ]
    for lo, hi, f in configs:
        eta = 1200 * ((hi - lo) / 100) ** (-1.9 if prefix == "a" else -2.3)
        if model == "Norris–Landzberg":
            eta *= f**0.33 * np.exp(1414 * (1 / (hi + 273.15) - 1 / 373.15))
        if prefix == "b":
            eta *= 1.25
        for t in eta * rng.weibull(2.5, 18):
            stop = eta * 1.15
            rows.append(
                {
                    "Cycles": round(min(t, stop), 6),
                    "Status": "Failed" if t <= stop else "Censored",
                    "Minimum": lo + 273.15,
                    "Maximum": hi + 273.15,
                    "Frequency": f,
                    "Count": 1,
                }
            )
    return rows


def solve_regression(z, logt, event, count):
    # Analytic gradients/Hessian through autograd, with normalized predictors.
    def fun(t):
        return objective(t, z, logt, event, count)

    jac = grad(fun)
    candidates = []
    start = np.linalg.lstsq(z[event == 1], logt[event == 1], rcond=None)[0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for shape in [0.7, 1.5, 3.0]:
            initial = np.r_[start, np.log(shape)]
            initial[0] += 0.3
            opt = minimize(
                fun,
                initial,
                jac=jac,
                method="L-BFGS-B",
                bounds=[(None, None)] * z.shape[1] + [(np.log(0.05), np.log(100.0))],
                options={"maxiter": 3000, "ftol": 1e-12, "gtol": 1e-7, "maxls": 50},
            )
            if (
                opt.success
                and np.isfinite(opt.fun)
                and np.max(np.abs(jac(opt.x))) / count.sum() < 1e-5
            ):
                candidates.append(opt)
    if not candidates:
        raise ValueError(
            "The Weibull likelihood did not converge to a finite stationary fit. Check data and test-condition coverage."
        )
    best = min(candidates, key=lambda o: o.fun)
    theta = best.x
    beta = float(np.exp(theta[-1]))
    if beta < 0.05001 or beta > 99.99:
        raise ValueError(
            "Weibull shape reached the fitting limit; the data do not identify a stable finite spread."
        )
    info = np.asarray(hessian(fun)(theta), dtype=float)
    cov = None
    notices = []
    if (
        np.isfinite(info).all()
        and np.linalg.eigvalsh(info).min() > 0
        and np.linalg.cond(info) < 1e12
    ):
        cov = np.linalg.inv(info)
    else:
        notices.append(
            "Confidence intervals unavailable: the observed information is singular or ill-conditioned."
        )
    return theta, beta, cov, notices, float(-best.fun)
