"""Censored Weibull regression for static-stress physical life models.

Stored observations use hours, kelvin and canonical stress units. Display-unit
changes preserve the fit; changes to the actual model or data require a refit.
"""

import hashlib
import json

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.spatial import ConvexHull, QhullError
from scipy.stats import norm

from life_data import validated_counts
from stress_units import convert_stress
from thermal_fitting import interval as interval
from thermal_fitting import log_prediction as log_prediction
from thermal_fitting import solve_regression

SETTINGS = {"mechanism_fits": {}, "mechanism_fit_confidence": 95.0}
VIEW = {"mechanism_fit_diagnostics": False, "mechanism_fit_points": True, "mechanism_fit_ci": True}
HOURS = {"hours": 1.0, "days": 24.0, "years": 365.25 * 24.0}
NOTES = [
    "Fits use censored Weibull maximum likelihood with a common shape across conditions. Failed observations contribute density; runouts contribute survival. Counts are multiplicities of independent units. Stored times and likelihoods use hours.",
    "Characteristic life eta follows the selected physical life equation. Activation energy and acceleration coefficients are signed estimates. Eyring estimates alpha as well as Ea; separating ln(T) and 1/T requires at least three distinct temperatures and can be weak even with a full-rank design. Review coefficient intervals before extrapolating.",
    "Intervals use the inverse observed likelihood Hessian and full parameter covariance. Shape, life and acceleration-factor bounds use log transforms. These are pointwise asymptotic confidence intervals, not individual-unit prediction bands, qualification confidence or model-selection uncertainty.",
    "Observed-versus-predicted plots show raw failure times and runout limits against predicted median life. Assumes independent units, non-informative censoring, one dominant mechanism and a common Weibull shape. Extrapolation is flagged outside the tested transformed-condition region.",
    "Fitted reference and projected life are Weibull characteristic life (63.2% failed), not mean life or median. Mission damage uses characteristic life as its endpoint and remains a point estimate, not a failure probability. Fitted uncertainty is not propagated through missions.",
    "Model forms: https://www.itl.nist.gov/div898/handbook/apr/section1/apr152.htm. Censored estimation: https://www.itl.nist.gov/div898/handbook/apr/section4/apr413.htm. Synthetic examples are illustrative, not material evidence.",
]


def context(s, prefix="a"):
    from eyring_models import MODEL, stress_info
    from mission_profiles import context as mission_context

    c = mission_context(s)
    if c["thermal"]:
        raise ValueError("Use thermal fitting for cycle observations.")
    spec = {"model": s["mechanism"], "kind": c["kind"], "canonical": c["canonical"]}
    if s["mechanism"] == MODEL:
        spec.update(
            form=s["eyring_form"],
            interaction=bool(s["eyring_interaction"]) if c["kind"] else False,
            basis=1.0,
        )
        if c["kind"]:
            _, code, unit, _, _ = stress_info(s)
            basis = float(
                convert_stress(s[prefix + "_eyring_" + code + "_basis"], unit, c["canonical"])
            )
            if not np.isfinite(basis) or basis <= 0:
                raise ValueError("Stress normalization must be positive and finite.")
            spec["basis"] = float(f"{basis:.12g}")
    return c, spec


def key(s, prefix):
    return context(s, prefix)[0]["bank"] + "|" + prefix


def bank(s, prefix):
    return s.get("mechanism_fits", {}).get(
        key(s, prefix), {"source": "Specified coefficients", "rows": []}
    )


def signature(rows, spec, confidence):
    return hashlib.sha256(
        json.dumps([rows, spec, float(confidence)], sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def active_fit(s, prefix):
    b = bank(s, prefix)
    if b["source"] != "Fit from data":
        return None
    f = b.get("fit")
    spec = context(s, prefix)[1]
    if not f or f["signature"] != signature(b["rows"], spec, s["mechanism_fit_confidence"]):
        raise ValueError(
            "Data, model or confidence changed. Select Fit mechanism model to update results."
        )
    return f


def columns(spec):
    return ["Time", "Status", "Temperature"] + (["Stress"] if spec["kind"] else []) + ["Count"]


def frame(rows, spec, temp_unit="K", time_unit="hours", stress_unit=None, to_display=True):
    d = pd.DataFrame(rows, columns=columns(spec))
    d["Time"] = pd.to_numeric(d.Time, errors="coerce") * (
        1 / HOURS[time_unit] if to_display else HOURS[time_unit]
    )
    d["Temperature"] = convert_stress(
        pd.to_numeric(d.Temperature, errors="coerce"),
        "K" if to_display else temp_unit,
        temp_unit if to_display else "K",
    )
    if spec["kind"]:
        unit = stress_unit or spec["canonical"]
        d["Stress"] = convert_stress(
            pd.to_numeric(d.Stress, errors="coerce"),
            spec["canonical"] if to_display else unit,
            unit if to_display else spec["canonical"],
        )
    return d


def features(d, spec):
    t = np.asarray(d["Temperature"], dtype=float)
    xs = [1000 / t]
    if spec["model"] == "Generalized Eyring":
        xs.append(np.log(t))
        if spec["kind"]:
            stress = np.asarray(d["Stress"], dtype=float) / spec["basis"]
            g = np.log(stress) if spec["form"] == "Temperature + power stress" else stress
            xs.append(g)
            if spec["interaction"]:
                xs.append(1000 * g / t)
    elif spec["kind"]:
        xs.append(-np.log(np.asarray(d["Stress"], dtype=float)))
    return np.column_stack(xs)


def validate(rows, spec):
    d = pd.DataFrame(rows)
    required = columns(spec)[:-1]
    if d.empty or not set(required).issubset(d):
        raise ValueError(
            "Enter time, outcome, temperature"
            + (" and stress" if spec["kind"] else "")
            + " for each observation."
        )
    for c in ["Time", "Temperature"] + (["Stress"] if spec["kind"] else []):
        d[c] = pd.to_numeric(d[c], errors="coerce")
        if not np.isfinite(d[c]).all() or (d[c] <= 0).any():
            raise ValueError(c + " must be positive and finite (stored temperatures are K).")
    if spec["kind"] == "Humidity" and (d.Stress > 100).any():
        raise ValueError("Humidity must be at most 100% RH.")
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
                "censored": "Censored",
                "runout": "Censored",
                "0": "Censored",
                "0.0": "Censored",
            }
        )
    )
    if d.Status.isna().any():
        raise ValueError("Use Failed or Censored for each outcome.")
    if "Count" not in d:
        d["Count"] = 1
    d["Count"] = validated_counts(d)
    x = features(d, spec)
    if not np.isfinite(x).all():
        raise ValueError("Transformed stresses are outside the supported numerical range.")
    sd = x.std(axis=0)
    if np.any(sd < 1e-10):
        raise ValueError("Vary each modeled stress to identify the coefficients.")
    z = np.column_stack([np.ones(len(x)), (x - x.mean(axis=0)) / sd])
    if np.linalg.matrix_rank(z) < z.shape[1] or np.linalg.cond(z) > 1e6:
        raise ValueError(
            "Test conditions are confounded. Independently vary stress; Eyring needs at least three temperatures to separate alpha and Ea."
        )
    failed = d[d.Status == "Failed"]
    group = ["Temperature"] + (["Stress"] if spec["kind"] else [])
    if len(failed[["Time"] + group].drop_duplicates()) < z.shape[1] + 1:
        raise ValueError(
            "Include at least "
            + str(z.shape[1] + 1)
            + " distinct failures to estimate coefficients and lifetime spread."
        )
    if not (failed.groupby(group).Time.nunique() >= 2).any():
        raise ValueError(
            "Include different failure times at one condition to estimate lifetime spread."
        )
    return d[columns(spec)].reset_index(drop=True)


def fit(rows, spec, confidence=95.0):
    from mechanism_models import KB

    if not 0 < float(confidence) < 100:
        raise ValueError("Confidence must be between 0 and 100.")
    d = validate(rows, spec)
    x = features(d, spec)
    center = x.mean(axis=0)
    scale = x.std(axis=0)
    z = np.column_stack([np.ones(len(x)), (x - center) / scale])
    count = d.Count.to_numpy()
    event = (d.Status == "Failed").to_numpy().astype(float)
    theta, beta, cov, notices, ll = solve_regression(z, np.log(d.Time.to_numpy()), event, count)
    specifications = [("ea", "Activation energy Ea (eV)", 1, 1000 * KB)]
    if spec["model"] == "Generalized Eyring":
        specifications.append(("alpha", "Temperature exponent alpha", 2, 1.0))
        if spec["kind"]:
            specifications.append(("b", "Stress coefficient B", 3, 1.0))
            if spec["interaction"]:
                specifications.append(("c", "Interaction coefficient C (K)", 4, 1000.0))
    elif spec["kind"]:
        specifications.append(("n", "Stress exponent n", 2, 1.0))
    coefficients = {}
    parameters = []
    crit = norm.ppf((1 + confidence / 100) / 2)
    for name, label, i, mult in specifications:
        factor = mult / scale[i - 1]
        point = float(theta[i] * factor)
        se = float(np.sqrt(cov[i, i]) * abs(factor)) if cov is not None else None
        coefficients[name] = point
        parameters.append(
            {
                "Parameter": label,
                "Estimate": point,
                "Standard error": se,
                "Lower CI": point - crit * se if se is not None else None,
                "Upper CI": point + crit * se if se is not None else None,
            }
        )
    for name, i in [
        ("Weibull shape beta", len(theta) - 1),
        ("Characteristic life at centered predictors (hours)", 0),
    ]:
        if abs(theta[i]) > 690:
            raise ValueError("Fitted life is outside the supported numerical range.")
        point = float(np.exp(theta[i]))
        se = float(np.sqrt(cov[i, i])) if cov is not None else None
        parameters.append(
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
    if coefficients["ea"] < 0 or coefficients.get("n", 0) < 0:
        notices.append(
            "Negative fitted activation energy or stress exponent: review the mechanism before extrapolating."
        )
    if spec["model"] == "Generalized Eyring":
        notices.append(
            "Eyring fits estimate both alpha and Ea; their effects can be difficult to separate. Review the coefficient intervals."
        )
    f = {
        "spec": spec,
        "signature": signature(rows, spec, confidence),
        "confidence": float(confidence),
        "theta": theta.tolist(),
        "center": center.tolist(),
        "scale": scale.tolist(),
        "covariance": cov.tolist() if cov is not None else None,
        "coefficients": coefficients,
        "parameters": parameters,
        "rows": json.loads(d.to_json(orient="records")),
        "beta": beta,
        "loglik": ll,
        "bic": float(len(theta) * np.log(count.sum()) - 2 * ll),
        "failures": int(sum(count * event)),
        "runouts": int(sum(count * (1 - event))),
        "notices": notices,
    }
    json.dumps(f, allow_nan=False)
    return f


def design_vector(f, temperature, stress=1.0):
    t, u = np.broadcast_arrays(np.atleast_1d(temperature), np.atleast_1d(stress))
    x = features({"Temperature": t, "Stress": u}, f["spec"])
    return np.column_stack(
        [np.ones(len(x)), (x - np.asarray(f["center"])) / np.asarray(f["scale"])]
    )


def canonical_stress(f, p, side="use", stress=None):
    if not f["spec"]["kind"]:
        return 1.0
    unit = p.get("raw_unit", p.get("fit_stress_unit", f["spec"]["canonical"]))
    return convert_stress(
        p[side + "_stress"] if stress is None else stress, unit, f["spec"]["canonical"]
    )


def prediction(f, p, side, unit, q=None):
    from mechanism_models import checked_exp

    z = design_vector(f, p[side + "_k"], canonical_stress(f, p, side))
    value, g = log_prediction(f, z, q)
    value -= np.log(HOURS[unit])
    lo, hi = interval(f, value, g)
    return (
        checked_exp(float(value[0]), "Fitted life"),
        float(lo[0]) if lo is not None and np.isfinite(lo[0]) else None,
        float(hi[0]) if hi is not None and np.isfinite(hi[0]) else None,
    )


def predictions(f, p, unit):
    rows = []
    for side in ["use", "test"]:
        for label, q in [("Characteristic life", None), ("B10", 0.1), ("Median (B50)", 0.5)]:
            v, lo, hi = prediction(f, p, side, unit, q)
            rows.append(
                {
                    "Conditions": side.title(),
                    "Life statistic": label,
                    "Life (" + unit + ")": v,
                    "Lower CI": lo,
                    "Upper CI": hi,
                }
            )
    return rows


def extrapolates(f, p):
    # Check independent physical predictors, excluding derived ln(T)/interaction
    # terms: the curved Eyring feature surface would flag interpolation as outside.
    data = pd.DataFrame(f["rows"])
    x = (1000 / data.Temperature.to_numpy())[:, None]
    u = np.array([1000 / p["use_k"]])
    if f["spec"]["kind"]:
        stress = data.Stress.to_numpy()
        query = float(canonical_stress(f, p))
        exponential = f["spec"].get("form") == "Temperature + exponential stress"
        x = np.column_stack([x, stress if exponential else np.log(stress)])
        u = np.r_[u, query if exponential else np.log(query)]
    center = x.mean(axis=0)
    scale = x.std(axis=0)
    if x.shape[1] == 1:
        return bool(u[0] < x[:, 0].min() or u[0] > x[:, 0].max())
    try:
        hull = ConvexHull((x - center) / scale)
        q = (u - center) / scale
        return bool(np.any(hull.equations[:, :-1] @ q + hull.equations[:, -1] > 1e-8))
    except QhullError:
        return True


def attach(design, f, unit, notices):
    design["fit"] = f
    if f:
        design["predictions"] = predictions(f, design["conditions"], unit)
        notices.extend(design["label"] + ": " + n for n in f["notices"])
        if extrapolates(f, design["conditions"]):
            notices.append(
                design["label"]
                + ": use conditions are outside the tested predictor region; life is extrapolated."
            )


def add_band(fig, d, x, logs, test_k=None, test_stress=None, equivalent=False, exposure=1.0):
    f = d.get("fit")
    if not f or (equivalent and exposure == 0):
        return []
    p = d["conditions"]
    zu = design_vector(f, p["use_k"], canonical_stress(f, p))
    zt = design_vector(
        f, p["test_k"] if test_k is None else test_k, canonical_stress(f, p, "test", test_stress)
    )
    gradient = np.column_stack([zu - zt, np.zeros(len(zt))])
    lo, hi = interval(f, logs, gradient)
    if lo is None:
        return []
    mask = np.isfinite(lo) & np.isfinite(hi)
    color = "rgba(39,107,154,0.14)" if d["label"] == "Design A" else "rgba(190,117,57,0.14)"
    fig.add_trace(
        go.Scatter(
            x=np.asarray(x)[mask],
            y=lo[mask],
            mode="lines",
            line=dict(width=0),
            showlegend=False,
            hoverinfo="skip",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=np.asarray(x)[mask],
            y=hi[mask],
            mode="lines",
            line=dict(width=0),
            fill="tonexty",
            fillcolor=color,
            name=d["label"] + " fitted CI",
            hoverinfo="skip",
        )
    )
    return list(lo[mask]) + list(hi[mask])


def diagnostic(r, selected, show_comparison, show_points=True):
    fig = go.Figure()
    values = []
    for d in r.designs:
        f = d.get("fit")
        if not f or (not show_comparison and d["label"] != selected):
            continue
        data = pd.DataFrame(f["rows"])
        z = design_vector(f, data.Temperature, data.Stress if f["spec"]["kind"] else 1.0)
        logs = log_prediction(f, z, 0.5)[0] - np.log(HOURS[r.unit])
        if np.any(np.abs(logs) > 690):
            raise ValueError("Diagnostic predictions are outside the supported numerical range.")
        pred = np.exp(logs)
        observed = data.Time / HOURS[r.unit]
        values.extend(pred)
        values.extend(observed)
        if show_points:
            for status, symbol in [("Failed", "circle"), ("Censored", "triangle-right")]:
                mask = data.Status == status
                fig.add_trace(
                    go.Scatter(
                        x=pred[mask],
                        y=observed[mask].to_numpy(),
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
            title="Predicted median life (" + r.unit + ")",
            type="log",
            range=np.log10([low, high]).tolist(),
        ),
        yaxis=dict(
            title="Observed failure / runout time (" + r.unit + ")",
            type="log",
            range=np.log10([low, high]).tolist(),
        ),
    )
    return fig


def observation_frame(r, d):
    f = d["fit"]
    p = d["conditions"]
    stress_unit = p.get(
        "raw_unit", r.density_unit if r.mechanism == "Black’s equation" else f["spec"]["canonical"]
    )
    return frame(f["rows"], f["spec"], r.temp_unit, r.unit, stress_unit)


def example(spec, prefix="a"):
    rng = np.random.default_rng(2041 if prefix == "a" else 2042)
    rows = []
    if spec["kind"] == "Humidity":
        stresses = [30.0, 60.0, 90.0]
    elif spec["kind"] == "Current density":
        stresses = [1e5, 3e5, 1e6]
    else:
        stresses = [0.5, 1.0, 2.0] if spec["kind"] else [1.0]
    temperatures = (
        [293.15, 333.15, 373.15, 423.15, 473.15]
        if spec["model"] == "Generalized Eyring"
        else [323.15, 353.15, 393.15]
    )
    # Centered synthetic coefficients keep examples well-scaled for any stress basis.
    configs = [{"Temperature": t, "Stress": u} for t in temperatures for u in stresses]
    x = features(pd.DataFrame(configs), spec)
    center = x.mean(axis=0)
    from mechanism_models import KB

    coefficients = [(0.6 if prefix == "a" else 0.5) / (1000 * KB)]
    if spec["model"] == "Generalized Eyring":
        coefficients.append(-1.0)
        if spec["kind"]:
            coefficients.append(-0.5 / max(x[:, 2].std(), 1e-9))
            if spec["interaction"]:
                coefficients.append(-0.1 / max(x[:, 3].std(), 1e-9))
    elif spec["kind"]:
        coefficients.append(2.0 if prefix == "a" else 1.5)
    for cfg, features_row in zip(configs, x, strict=False):
        eta = (1200 if prefix == "a" else 1600) * np.exp(
            (features_row - center) @ np.array(coefficients)
        )
        stop = eta * 1.1
        for time in eta * rng.weibull(2.5, 24):
            row = {
                "Time": round(min(time, stop), 8),
                "Status": "Failed" if time <= stop else "Censored",
                "Temperature": cfg["Temperature"],
                "Count": 1,
            }
            if spec["kind"]:
                row["Stress"] = cfg["Stress"]
            rows.append(row)
    return rows
