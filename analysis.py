"""Validated life data and a small adapter around the reliability package."""

import io
import re
import threading
import warnings
from contextlib import redirect_stdout
from dataclasses import dataclass

import matplotlib

matplotlib.use("Agg")
import numpy as np
import pandas as pd
from reliability.Distributions import Exponential_Distribution, Lognormal_Distribution
from reliability.Fitters import Fit_Weibull_2P_grouped
from reliability.Nonparametric import KaplanMeier
from reliability.Utils import extract_CI
from scipy.optimize import OptimizeWarning
from scipy.stats import beta as beta_distribution

from adjusted_weibull import AdjustedWeibull, quantile_table
from compound_models import CompoundWeibull
from estimates import validate_quantiles
from fitting import OPTIMIZERS, validate_options
from life_data import event_times, validated_counts, with_counts
from models import MODEL_SPECS
from models import MODELS as MODELS

STATUS = {
    "failed": "Failed",
    "failure": "Failed",
    "f": "Failed",
    "1": "Failed",
    "1.0": "Failed",
    "censored": "Censored",
    "right censored": "Censored",
    "right-censored": "Censored",
    "suspended": "Censored",
    "suspension": "Censored",
    "c": "Censored",
    "s": "Censored",
    "0": "Censored",
    "0.0": "Censored",
}
# Some upstream functions print warnings; serialize capture across Streamlit sessions.
FIT_LOCK = threading.RLock()


def sample_data():
    return pd.DataFrame(
        {
            "Time": [
                230,
                410,
                560,
                625,
                710,
                790,
                880,
                940,
                1010,
                1090,
                1160,
                1240,
                1325,
                1410,
                1530,
                1660,
                1820,
                2050,
                900,
                1200,
                1500,
                1800,
                2100,
                2100,
            ],
            "Status": ["Failed"] * 18 + ["Censored"] * 6,
        }
    )


def validate_data(frame):
    """Never silently drop incomplete rows or coerce unknown censoring codes."""
    if not {"Time", "Status"}.issubset(frame.columns):
        raise ValueError("Choose a time column and a status column.")
    data = with_counts(frame)[["Time", "Status", "Count"]].copy().reset_index(drop=True)
    if data.empty:
        raise ValueError("Add your observations or load the example to begin.")
    if len(data) > 10000:
        raise ValueError("Use at most 10,000 observations in this version.")
    times = pd.to_numeric(data.Time, errors="coerce")
    bad = ~np.isfinite(times.to_numpy(dtype=float)) | (times < 0)
    if bad.any():
        rows = ", ".join(str(i + 1) for i in np.flatnonzero(bad)[:8])
        raise ValueError(
            f"Time must be a finite number greater than zero, or exactly zero for a failure. Check data row(s): {rows}."
        )
    statuses = data.Status.astype(str).str.strip().str.lower().map(STATUS)
    if statuses.isna().any():
        rows = ", ".join(str(i + 1) for i in np.flatnonzero(statuses.isna())[:8])
        raise ValueError(
            f"Unrecognized status in data row(s): {rows}. Use Failed or Censored (1 = failed, 0 = censored)."
        )
    data["Time"] = times.astype(float)
    data["Status"] = statuses
    if ((data.Time == 0) & (data.Status == "Censored")).any():
        raise ValueError(
            "Censored times must be greater than zero. Time zero is reserved for observed failures."
        )
    data["Count"] = validated_counts(data)
    failures = data.loc[data.Status == "Failed", "Time"]
    if data.loc[data.Status == "Failed", "Count"].sum() < 3:
        raise ValueError(
            "Add at least 3 observed failures to fit and compare models. Censored observations do not count as failures."
        )
    if failures.nunique() < 2:
        raise ValueError("Failure times must contain at least two different values to fit a model.")
    if failures[failures > 0].nunique() < 2:
        raise ValueError(
            "Add at least two distinct positive failure times; zero-time failures cannot determine Weibull shape and scale."
        )
    return data


@dataclass
class Analysis:
    fits: dict
    comparison: pd.DataFrame
    empirical: object
    notices: list
    confidence: float


def _exponential_in_original_units(fit, scale, failure_count, confidence):
    """Undo time normalization, including the failure-density Jacobian in scores.

    The upstream exponential optimizer has absolute tolerances that can stop too
    early for rates near zero. Fit times near one, then return every displayed
    quantity to the user's units. Survival terms have no Jacobian contribution.
    """
    for attr in ["Lambda", "Lambda_SE", "Lambda_lower", "Lambda_upper"]:
        setattr(fit, attr, getattr(fit, attr) / scale)
    for attr in ["Lambda_inv", "Lambda_SE_inv", "Lambda_lower_inv", "Lambda_upper_inv"]:
        setattr(fit, attr, getattr(fit, attr) * scale)
    columns = ["Point Estimate", "Standard Error", "Lower CI", "Upper CI"]
    fit.results.loc[fit.results.Parameter == "Lambda", columns] /= scale
    fit.results.loc[fit.results.Parameter == "1/Lambda", columns] *= scale
    if "Gamma" in fit.results.Parameter.values:
        for attr in ["gamma", "gamma_SE", "gamma_lower", "gamma_upper"]:
            setattr(fit, attr, getattr(fit, attr) * scale)
        fit.results.loc[fit.results.Parameter == "Gamma", columns] *= scale
    fit.quantiles.loc[:, ["Lower Estimate", "Point Estimate", "Upper Estimate"]] *= scale
    fit.distribution = Exponential_Distribution(
        Lambda=fit.Lambda, gamma=fit.gamma, Lambda_SE=fit.Lambda_SE, CI=confidence
    )
    correction = failure_count * np.log(scale)
    fit.loglik -= correction
    fit.loglik2 += 2 * correction
    fit.BIC += 2 * correction
    if isinstance(fit.AICc, (float, int, np.number)):
        fit.AICc += 2 * correction
    fit.goodness_of_fit["Value"] = [fit.loglik, fit.AICc, fit.BIC, fit.AD]
    return fit


def _lognormal_in_original_units(fit, scale, failure_count, confidence):
    """Undo time normalization without changing dimensionless uncertainty.

    Subtracting log(scale) centers the fitted log-times near zero. The upstream
    optimizer can otherwise report success before reaching the maximum; the
    NIST censored-data example exposes a material error in its default fit.
    """
    shift = np.log(scale)
    for attr in ["mu", "mu_lower", "mu_upper"]:
        setattr(fit, attr, getattr(fit, attr) + shift)
    fit.results.loc[fit.results.Parameter == "Mu", ["Point Estimate", "Lower CI", "Upper CI"]] += (
        shift
    )
    fit.quantiles.loc[:, ["Lower Estimate", "Point Estimate", "Upper Estimate"]] *= scale
    fit.distribution = Lognormal_Distribution(
        mu=fit.mu,
        sigma=fit.sigma,
        mu_SE=fit.mu_SE,
        sigma_SE=fit.sigma_SE,
        Cov_mu_sigma=fit.Cov_mu_sigma,
        CI=confidence,
    )
    correction = failure_count * shift
    fit.loglik -= correction
    fit.loglik2 += 2 * correction
    fit.BIC += 2 * correction
    if isinstance(fit.AICc, (float, int, np.number)):
        fit.AICc += 2 * correction
    fit.goodness_of_fit["Value"] = [fit.loglik, fit.AICc, fit.BIC, fit.AD]
    return fit


def fit_models(
    data,
    models,
    confidence=0.95,
    *,
    method="MLE",
    optimizer="Automatic",
    force_beta=None,
    normal_sigma=None,
    lognormal_sigma=None,
    quantiles=(0.1, 0.5, 0.9),
    progress=None,
):
    validate_options(
        method,
        optimizer,
        {
            "Weibull shape": force_beta,
            "Normal sigma": normal_sigma,
            "Lognormal sigma": lognormal_sigma,
        },
    )
    data = validate_data(data)
    if not models or any(name not in MODELS for name in models):
        raise ValueError("Select at least one supported distribution.")
    if not 0 < confidence < 1:
        raise ValueError("Confidence must be between 0 and 1.")
    quantiles = validate_quantiles(quantiles)
    failures, censored = event_times(data)
    grouped = bool((data.Count > 1).any())
    fits, rows, notices = {}, [], []
    with FIT_LOCK:
        for index, name in enumerate(models):
            if progress is not None:
                progress(index, name)
            output = io.StringIO()
            try:
                spec = MODEL_SPECS[name]
                if (failures == 0).any() and spec.adjustment not in {"ZI", "DSZI"}:
                    raise ValueError(
                        "Zero-time failures require Weibull ZI or Weibull DSZI. No rows were removed."
                    )
                if spec.adjustment and method != "MLE":
                    raise ValueError(
                        "This model requires maximum likelihood. Select MLE in Fitting options."
                    )
                if spec.compound:
                    if method != "MLE":
                        raise ValueError(
                            "This model requires maximum likelihood. Select MLE in Fitting options."
                        )
                    if len(np.unique(failures)) < 4:
                        raise ValueError(
                            "Use at least 4 distinct failure times for a two-component fit."
                        )
                if spec.family == "Beta" and (data.Time >= 1).any():
                    raise ValueError(
                        "Beta requires every failure and censored time to be strictly between 0 and 1. No rows were removed or rescaled."
                    )
                if spec.shifted and spec.count == 3 and len(np.unique(failures)) < 3:
                    raise ValueError("This model requires at least 3 distinct failure times.")
                with warnings.catch_warnings(record=True) as captured, redirect_stdout(output):
                    warnings.simplefilter("always")
                    # Upstream supplies a Jacobian even for derivative-free
                    # solvers. SciPy ignores it; this is not a failed fit.
                    warnings.filterwarnings(
                        "ignore",
                        message=r"Method (nelder-mead|powell) does not use gradient information \(jac\)\.",
                        category=RuntimeWarning,
                    )
                    scale = (
                        float(np.median(np.concatenate([failures, censored])))
                        if spec.family == "Exponential" or name == "Lognormal"
                        else 1.0
                    )
                    options = dict(
                        CI=confidence,
                        method=method,
                        optimizer=OPTIMIZERS[optimizer] if method == "MLE" else None,
                        show_probability_plot=False,
                        print_results=False,
                        quantiles=None,
                    )
                    if name == "Weibull" and force_beta is not None:
                        options["force_beta"] = force_beta
                    if name in {"Normal", "Lognormal"}:
                        sigma = normal_sigma if name == "Normal" else lognormal_sigma
                        if sigma is not None:
                            options["force_sigma"] = sigma
                    if spec.compound or spec.adjustment:
                        options.pop("method")
                        options.pop("quantiles")
                    # The native grouped fitter silently maps 'best' to TNC.
                    # Expanded observations honor the user's try-all choice.
                    if (
                        name == "Weibull"
                        and grouped
                        and not (method == "MLE" and optimizer == "Try all")
                    ):
                        table = pd.DataFrame(
                            {
                                "category": data.Status.map({"Failed": "F", "Censored": "C"}),
                                "time": data.Time,
                                "quantity": data.Count,
                            }
                        )
                        # reliability 0.9 passes maxiter to TNC, which uses its
                        # default evaluation limit. Hide only that known API
                        # warning; convergence failures remain visible below.
                        warnings.filterwarnings(
                            "ignore",
                            message="Unknown solver options: maxiter",
                            category=OptimizeWarning,
                        )
                        fit = Fit_Weibull_2P_grouped(dataframe=table, **options)
                        # This upstream fitter doesn't expose its success flag;
                        # it prints this warning when it returns an LS guess.
                        if "MLE estimates failed" in output.getvalue():
                            raise ValueError(
                                "The grouped Weibull optimizer did not converge; this model was excluded."
                            )
                        fit.data_method = "Grouped counts"
                    else:
                        fit = MODELS[name](
                            failures=failures / scale, right_censored=censored / scale, **options
                        )
                        fit.data_method = (
                            "Expanded counts" if grouped else "Individual observations"
                        )
                    if spec.compound:
                        fit.method = "Maximum Likelihood Estimation (MLE)"
                        fit.distribution = CompoundWeibull(
                            kind=spec.compound,
                            **{key: float(getattr(fit, key)) for key in spec.parameters},
                        )
                        fit.quantiles = pd.DataFrame(
                            {
                                "Quantile": quantiles,
                                "Lower Estimate": np.nan,
                                "Point Estimate": fit.distribution.quantile(quantiles),
                                "Upper Estimate": np.nan,
                            }
                        )
                        if "could not be obtained" in output.getvalue():
                            fit.results[["Standard Error", "Lower CI", "Upper CI"]] = np.nan
                    if spec.adjustment:
                        fit.distribution = AdjustedWeibull(
                            alpha=fit.alpha,
                            beta=fit.beta,
                            DS=getattr(fit, "DS", 1.0),
                            ZI=getattr(fit, "ZI", 0.0),
                        )
                        fit.quantiles = quantile_table(fit.distribution, quantiles)
                        # Boundary and singular-Hessian placeholders are not
                        # estimated uncertainty. Preserve point estimates only.
                        ci_columns = ["Standard Error", "Lower CI", "Upper CI"]
                        fit.results = fit.results.astype({c: float for c in ci_columns})
                        if "could not be obtained" in output.getvalue():
                            fit.results[ci_columns] = np.nan
                        boundary = fit.results.Parameter.isin(["DS", "ZI"]) & fit.results[
                            "Point Estimate"
                        ].isin([0.0, 1.0])
                        fit.results.loc[boundary, ci_columns] = np.nan
                    if not spec.compound and not spec.adjustment:
                        # Calculate requested estimates separately so a
                        # numerical CI failure in a tail cannot discard a fit.
                        lower, upper = fitted_time_bounds(fit.distribution, quantiles, confidence)
                        fit.quantiles = pd.DataFrame(
                            {
                                "Quantile": quantiles,
                                "Lower Estimate": lower,
                                "Point Estimate": fit.distribution.quantile(quantiles),
                                "Upper Estimate": upper,
                            }
                        )
                    if spec.family == "Exponential":
                        fit = _exponential_in_original_units(fit, scale, len(failures), confidence)
                    if name == "Lognormal":
                        fit = _lognormal_in_original_units(fit, scale, len(failures), confidence)
                    if name == "Exponential 2P":
                        # Upstream uses zero-width placeholders, not estimated
                        # threshold uncertainty. Display unavailable explicitly.
                        fit.results.loc[
                            fit.results.Parameter == "Gamma",
                            ["Standard Error", "Lower CI", "Upper CI"],
                        ] = np.nan
                if not np.isfinite(fit.BIC):
                    raise ValueError("The fit did not return a finite score.")
                # Upstream may return initial guesses if every optimizer fails.
                if method == "MLE" and (
                    getattr(fit, "success", True) is False
                    or getattr(fit, "optimizer", None) is None
                ):
                    raise ValueError("The optimizer did not converge; this model was excluded.")
                fits[name] = fit
                if spec.compound and len(failures) < 20:
                    notices.append(
                        f"{name}: fewer than 20 failures; two-component estimates can be unstable."
                    )
                rows.append(
                    {
                        "Model": name,
                        "BIC": float(fit.BIC),
                        "AICc": pd.to_numeric(fit.AICc, errors="coerce"),
                        "Log likelihood": float(fit.loglik),
                        "Anderson–Darling": float(fit.AD),
                    }
                )
                messages = [str(w.message) for w in captured]
                if output.getvalue().strip():
                    messages.append(re.sub(r"\x1b\[[0-9;]*m", "", output.getvalue().strip()))
                if messages:
                    notices.append(f"{name}: " + " · ".join(dict.fromkeys(messages)))
            except (
                ValueError,
                RuntimeError,
                FloatingPointError,
                np.linalg.LinAlgError,
                ZeroDivisionError,
            ) as exc:
                notices.append(f"{name} could not be fitted: {exc}")
        if progress is not None:
            progress(len(models), "Finishing calculation")
        if not fits:
            raise ValueError("No models could be fitted. " + " ".join(notices))
        empirical = KaplanMeier(
            failures=failures,
            right_censored=censored,
            CI=confidence,
            show_plot=False,
            print_results=False,
        )
    comparison = pd.DataFrame(rows).sort_values("BIC").reset_index(drop=True)
    comparison["Δ BIC"] = comparison.BIC - comparison.BIC.min()
    return Analysis(fits, comparison, empirical, notices, confidence)


def distribution_values(distribution, times, function="SF"):
    """Evaluate on the input scale, including Beta's bounded support.

    Upstream Beta rejects x > 1 instead of returning its limiting probability.
    SciPy is the upstream distribution backend; use it to handle those tails.
    Hazard is undefined once the Beta survival function reaches zero.
    """
    if isinstance(distribution, (CompoundWeibull, AdjustedWeibull)):
        return distribution.values(times, function)
    if distribution.name != "Beta":
        values = np.atleast_1d(np.asarray(times, dtype=float))
        # Upstream shifted HF/CHF call nonzero on a squeezed scalar with
        # NumPy 2. Supply two values and return the requested shape.
        x = np.repeat(values, 2) if values.size == 1 else values
        y = np.asarray(getattr(distribution, function)(xvals=x, show_plot=False))
        return float(y[0]) if np.ndim(times) == 0 else y[: len(values)]
    dist = beta_distribution(distribution.alpha, distribution.beta)
    with np.errstate(all="ignore"):
        if function == "HF":
            return np.where(dist.sf(times) > 0, dist.pdf(times) / dist.sf(times), np.nan)
        if function == "CHF":
            return -dist.logsf(times)
        return getattr(dist, {"SF": "sf", "CDF": "cdf", "PDF": "pdf"}[function])(times)


def fitted_survival_bounds(distribution, times, confidence):
    """Pointwise reliability bounds from the fitted distribution's covariance.

    The upstream routines reject zero and numerically saturated tails. Preserve
    those unavailable tail bounds as gaps instead of inventing a zero-width CI.
    """
    times = np.asarray(times, dtype=float)
    lower = np.full(times.shape, np.nan)
    upper = np.full(times.shape, np.nan)
    if distribution.name == "Beta" or isinstance(distribution, (CompoundWeibull, AdjustedWeibull)):
        return lower, upper
    bounded_below = distribution.name not in {"Normal", "Gumbel"}
    threshold = getattr(distribution, "gamma", 0)
    if bounded_below:
        lower[times <= threshold] = upper[times <= threshold] = 1.0
    point = np.asarray(distribution.SF(xvals=times, show_plot=False))
    valid = (point > 0) & (point < 1)
    if bounded_below:
        valid &= times > threshold
    indices = np.flatnonzero(valid)
    kwargs = {} if distribution.name == "Exponential" else {"CI_type": "reliability"}

    def bounds(x):
        with np.errstate(all="ignore"):
            lo, _, hi = distribution.SF(CI_x=x, CI=confidence, show_plot=False, **kwargs)
        return lo, hi

    if len(indices):
        try:
            lower[valid], upper[valid] = bounds(times[valid])
        except ValueError:
            # One saturated bound must not remove the rest of the model's band.
            for i in indices:
                try:
                    lower[i], upper[i] = bounds(float(times[i]))
                except ValueError:
                    continue
    return lower, upper


def survival_chart(result, selected, data, mission, unit, **options):
    """Backward-compatible entry point for saved survival charts."""
    from life_plots import life_chart

    return life_chart(result, selected, data, mission, unit, **options)


def fitted_time_bounds(distribution, probabilities, confidence):
    """Pointwise time bounds at fixed failure probabilities, in original units.

    The library conditions shifted-model uncertainty on its fitted threshold.
    Unsupported models and numerical tail failures remain unavailable.
    """
    q = np.asarray(probabilities, dtype=float)
    lower, upper = np.full(q.shape, np.nan), np.full(q.shape, np.nan)
    if distribution.name == "Beta" or isinstance(distribution, (CompoundWeibull, AdjustedWeibull)):
        return lower, upper
    valid = np.isfinite(q) & (q > 0) & (q < 1)

    def bounds(values):
        with np.errstate(all="ignore"):
            return extract_CI(
                dist=distribution, func="CDF", CI_type="time", CI=confidence, CI_y=values
            )

    if valid.any():
        try:
            lower[valid], upper[valid] = bounds(q[valid])
        except (ValueError, FloatingPointError):
            for i in np.flatnonzero(valid):
                try:
                    lower.flat[i], upper.flat[i] = bounds([q.flat[i]])
                except (ValueError, FloatingPointError):
                    continue
    finite = np.isfinite(lower) & np.isfinite(upper) & (lower <= upper)
    return np.where(finite, lower, np.nan), np.where(finite, upper, np.nan)
