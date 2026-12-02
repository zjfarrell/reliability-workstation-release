"""Additional power-law estimators, fixed-end trend tests and MTBF targets."""

import warnings

import numpy as np
import pandas as pd
from scipy.optimize import OptimizeWarning, curve_fit
from scipy.stats import chi2, norm

from repairable_diagnostics import VIEWS as DIAGNOSTIC_VIEWS

METHODS = ["Crow–AMSAA MLE", "Crow–AMSAA bias-corrected", "Duane regression", "MCF least squares"]
PLOTS = [
    "Cumulative failures",
    "Failure intensity",
    "Instantaneous MTBF",
    "Cumulative MTBF",
    "Interarrival times",
]

PLOTS += DIAGNOSTIC_VIEWS
NOTES = [
    "Observation ends are fixed independently of failures (time-terminated histories). Failure-terminated tests are not inferred from an End row coinciding with a failure. Histories start at age zero; repairs do not reset age.",
    "The Laplace test uses failure ages divided by each system observation end, conditional on its event count. The pooled statistic combines these standardized ages; normal two-sided p-values are approximate and no multiple-test adjustment is applied. A nonsignificant test does not establish a constant process. Zero-failure histories contribute exposure but no trend evidence. Opposing system trends can cancel in the pooled test.",
    "HPP rate estimates and exact central Poisson rate bounds assume a homogeneous constant rate. They are descriptive alternatives, not automatically selected after a nonsignificant trend test. NHPP fitted intensity is the selected power-law derivative.",
    "Bias-corrected Crow-AMSAA uses beta=(N-1)/sum(log(T/t)) only for a common fixed observation end, including multiple comparable systems. M(T)=N/systems. Shape bounds are conditional gamma/chi-square bounds; no joint fitted curve CI is claimed for this correction.",
    "Duane is single-history OLS of log(t/i) on log(t), at observed failures. Growth slope a implies cumulative count M(t)=exp(-intercept) t^(1-a). The recorded End is used for end-of-observation predictions, not as another regression point. No fitted CI is claimed for this empirical regression.",
    "MCF least squares fits M(t)=(t/eta)^beta to nonparametric MCF points, matching the upstream nonlinear least-squares objective. Regression covariance treats the correlated MCF points as independent and its intervals are approximate, not a full-history likelihood fit.",
    "In interarrival charts, reciprocal intensity is a local rate summary, not the exact expected next waiting time for a changing NHPP. MTBF targets are point projections of the selected fitted curve. Instantaneous MTBF is 1/intensity; cumulative MTBF is t/M(t). Additional time is measured from the latest observation end for a continuing comparable system, not additional pooled fleet exposure. Projected growth requires continued improvement; it is not a guarantee from simply operating longer.",
    "References: https://www.itl.nist.gov/div898/handbook/apr/section4/apr452.htm ; https://itl.nist.gov/div898/software/dataplot/refman1/auxillar/trentest.htm ; https://reliability.readthedocs.io/en/latest/Mean%20cumulative%20function.html",
]


def trend_table(data, confidence):
    rows = []
    normalized = []
    total_exposure = 0
    total_n = 0
    crit = norm.ppf((1 + confidence) / 2)

    def row(label, ages, end, n, exposure):
        u = float(np.sqrt(12 / n) * np.sum(np.asarray(ages) - 0.5)) if n else None
        p = float(2 * norm.sf(abs(u))) if u is not None else None
        trend = (
            "Unavailable"
            if u is None
            else "Improving"
            if u < -crit
            else "Worsening"
            if u > crit
            else "No significant trend"
        )
        rate = n / exposure
        lo = float(chi2.ppf((1 - confidence) / 2, 2 * n) / (2 * exposure)) if n else 0.0
        hi = float(chi2.ppf((1 + confidence) / 2, 2 * (n + 1)) / (2 * exposure))
        return {
            "System": label,
            "Failures": n,
            "Exposure": exposure,
            "Laplace U": u,
            "Two-sided p": p,
            "Critical |U|": float(crit),
            "Trend": trend,
            "HPP rate": rate,
            "HPP rate lower": lo,
            "HPP rate upper": hi,
        }

    for system, g in data.groupby("System", sort=False):
        end = float(g.loc[g.Status == "End", "Time"].iloc[0])
        fail = g.loc[g.Status == "Failure", "Time"].to_numpy()
        ages = fail / end
        n = len(fail)
        rows.append(row(system, ages, end, n, end))
        normalized.extend(ages)
        total_n += n
        total_exposure += end
    if len(rows) > 1:
        rows.insert(0, row("All systems (pooled)", normalized, None, total_n, total_exposure))
    return pd.DataFrame(rows)


def fit_method(method, failures, ends, mcf, confidence):
    from repairable import fit_growth

    if method not in METHODS:
        raise ValueError("Choose a supported growth method.")
    if method == METHODS[0]:
        return fit_growth(failures, ends, confidence)
    reference = float(max(ends))
    beta_bounds = (None, None)
    cov = None
    if method == METHODS[1]:
        if not np.allclose(ends, reference, rtol=1e-12, atol=0):
            raise ValueError(
                "Bias correction requires a common fixed observation end. Select one system or use ordinary MLE."
            )
        n = len(failures)
        den = np.log(reference / failures).sum()
        if n < 2 or den <= 0:
            raise ValueError("Bias correction needs at least two failures before the common end.")
        beta = float((n - 1) / den)
        u = float(np.log(n / len(ends)))
        beta_bounds = tuple(
            float(chi2.ppf(q, 2 * n) / (2 * den))
            for q in [(1 - confidence) / 2, (1 + confidence) / 2]
        )
    elif method == METHODS[2]:
        if len(ends) != 1:
            raise ValueError(
                "Duane regression requires one selected system; do not pool overlapping histories."
            )
        t = np.sort(failures)
        if len(t) < 3 or len(np.unique(t)) < 3:
            raise ValueError("Duane regression needs at least three distinct failure ages.")
        slope, intercept = np.polyfit(np.log(t), np.log(t / np.arange(1, len(t) + 1)), 1)
        beta = float(1 - slope)
        if np.isclose(beta, 1.0, rtol=0, atol=1e-12):
            beta = 1.0
        u = float(-intercept + beta * np.log(reference))
        if beta <= 0 or not np.isfinite([beta, u]).all():
            raise ValueError(
                "Duane fit does not imply a positive increasing cumulative failure count."
            )
    else:
        t = mcf.Time.to_numpy(dtype=float)
        y = mcf.MCF.to_numpy(dtype=float)
        if len(t) < 3 or len(np.unique(t)) < 3:
            raise ValueError("MCF least squares needs at least three distinct failure ages.")
        logx = np.log(t / reference)
        b, u0 = np.polyfit(logx, np.log(y), 1)
        if b <= 0:
            raise ValueError("MCF points do not identify a positive power law.")

        # Same unweighted NLS objective as upstream, in normalized log parameters.
        def fn(x, u, logb):
            return np.exp(np.clip(u + np.exp(logb) * x, -700, 700))

        with warnings.catch_warnings():
            warnings.simplefilter("error", OptimizeWarning)
            try:
                par, pcov = curve_fit(
                    fn,
                    logx,
                    y,
                    p0=[u0, np.log(b)],
                    bounds=([-700, np.log(1e-6)], [700, np.log(1e6)]),
                    maxfev=10000,
                )
            except (OptimizeWarning, RuntimeError, ValueError):
                raise ValueError(
                    "MCF least-squares fit did not converge with estimable covariance."
                ) from None
        u = float(par[0])
        beta = float(np.exp(par[1]))
        j = np.diag([1.0, beta])
        cov = j @ pcov @ j
        if (
            not np.isfinite(cov).all()
            or np.linalg.eigvalsh(cov).min() <= 0
            or np.linalg.cond(cov) > 1e14
        ):
            cov = None
        else:
            width = norm.ppf((1 + confidence) / 2) * np.sqrt(cov[1, 1]) / beta
            if width < 690:
                beta_bounds = tuple(beta * np.exp([-width, width]))
    lo, hi = beta_bounds
    trend = (
        ("Improving" if hi < 1 else "Worsening" if lo > 1 else "No clear trend")
        if lo is not None
        else (
            "Improving (point estimate)"
            if beta < 1
            else "Worsening (point estimate)"
            if beta > 1
            else "Constant (point estimate)"
        )
    )
    return {
        "reference": reference,
        "log_mcf": u,
        "beta": beta,
        "covariance": cov.tolist() if cov is not None else None,
        "beta_lower": lo,
        "beta_upper": hi,
        "trend": trend,
        "method": method,
    }


def mtbf(model, times, kind="Instantaneous"):
    t = np.asarray(times, dtype=float)
    b = model["beta"]
    logs = np.log(t) - model["log_mcf"] - b * np.log(t / model["reference"])
    if kind == "Instantaneous":
        logs -= np.log(b)
    with np.errstate(over="ignore"):
        return np.where(np.abs(logs) < 690, np.exp(np.clip(logs, -690, 690)), np.nan)


def target_plan(result, target, kind="Instantaneous"):
    if (
        isinstance(target, bool)
        or not isinstance(target, (int, float, np.number))
        or not np.isfinite(target)
        or not 0 < target <= 1e15
    ):
        raise ValueError("Target MTBF must be positive and at most 1e15.")
    if kind not in ["Instantaneous", "Cumulative"]:
        raise ValueError("Choose instantaneous or cumulative MTBF.")
    if result.model is None:
        return {
            "Status": "Model unavailable",
            "Target MTBF": float(target),
            "MTBF definition": kind,
            "Target age": None,
            "Additional operating time": None,
        }
    m = result.model
    end = m["reference"]
    current = float(mtbf(m, [end], kind)[0])
    age = None
    additional = None
    if not np.isfinite(current):
        status = "Current MTBF outside numerical range"
    elif current >= target or np.isclose(current, target, rtol=1e-12, atol=0):
        age = end
        additional = 0.0
        status = "Already reached at observation end"
    elif m["beta"] >= 1:
        status = "Not reachable under fitted trend"
    else:
        logage = np.log(end) + np.log(target / current) / (1 - m["beta"])
        if logage > 690:
            status = "Target age outside numerical range"
        else:
            age = float(np.exp(logage))
            additional = age - end
            status = "Extrapolated beyond observation end"
    return {
        "Status": status,
        "Target MTBF": float(target),
        "MTBF definition": kind,
        "Current fitted MTBF": current if np.isfinite(current) else None,
        "Target age": age,
        "Additional operating time": additional,
    }


def interarrival_points(data):
    rows = []
    for system, g in data.groupby("System", sort=False):
        t = np.sort(g.loc[g.Status == "Failure", "Time"].to_numpy())
        ends = float(g.loc[g.Status == "End", "Time"].iloc[0])
        last = 0.0
        for i, age in enumerate(t, 1):
            rows.append(
                {
                    "System": system,
                    "Time": float(age),
                    "Gap": float(age - last),
                    "Event": "Failure",
                    "Cumulative MTBF": float(age / i),
                }
            )
            last = age
        if ends > last:
            rows.append(
                {
                    "System": system,
                    "Time": ends,
                    "Gap": float(ends - last),
                    "Event": "Censored tail",
                    "Cumulative MTBF": None,
                }
            )
    return pd.DataFrame(rows, columns=["System", "Time", "Gap", "Event", "Cumulative MTBF"])
