"""Single- and dual-stress ALT fitting, predictions, and portable results."""

import io
import re
import warnings
from contextlib import redirect_stdout
from dataclasses import dataclass

import autograd.numpy as anp
import numpy as np
import pandas as pd
from autograd import hessian, jacobian
from reliability import ALT_fitters, Distributions
from scipy.stats import norm

from analysis import FIT_LOCK, STATUS
from estimates import validate_quantiles
from fitting import OPTIMIZERS
from life_data import validated_counts, with_counts
from stress_units import STRESS_UNITS

FAMILIES = ["Weibull", "Lognormal", "Normal", "Exponential"]
RELATIONSHIPS = ["Exponential", "Eyring", "Power"]
ALT_MODELS = [f"{family} / {relationship}" for family in FAMILIES for relationship in RELATIONSHIPS]
DUAL_RELATIONSHIPS = ["Dual Exponential", "Power Exponential", "Dual Power"]
DUAL_MODELS = [
    f"{family} / {relationship}" for family in FAMILIES for relationship in DUAL_RELATIONSHIPS
]

ALT_SETTINGS = {
    "unit": "hours",
    "models": ["Weibull / Exponential", "Lognormal / Exponential"],
    "confidence": 95.0,
    "optimizer": "Try all",
    "stress_unit": "°C",
    "stress_name": "Temperature",
    "stress_type": "Temperature",
    "stress_custom_unit": "",
}
ALT_VIEW = {
    "selected": "Weibull / Exponential",
    "use_stress": 25.0,
    "mission": 1000.0,
    "plot_view": "Life vs stress",
    "show_points": True,
    "show_fitted_ci": True,
    "show_km": False,
    "show_km_ci": False,
    "life_percentiles": "10, 50, 90",
}
ALT_VIEWS = ["Life vs stress", "Survival by stress", "Weibull probability by stress"]
DUAL_SETTINGS = {
    **ALT_SETTINGS,
    "models": ["Weibull / Power Exponential", "Lognormal / Power Exponential"],
    "stress_unit2": "%RH",
    "stress_name2": "Humidity",
    "stress_type2": "Humidity",
    "stress_custom_unit2": "",
}
DUAL_VIEW = {
    **ALT_VIEW,
    "selected": "Weibull / Power Exponential",
    "use_stress2": 50.0,
    "plot_view": "Life heatmap",
}
DUAL_VIEWS = ["Life heatmap", "Survival by stress", "Weibull probability by stress"]


def stress_values(values, unit):
    if unit not in STRESS_UNITS:
        raise ValueError("Choose a supported stress unit.")
    try:
        x = np.asarray(values, dtype=float)
    except (TypeError, ValueError):
        raise ValueError("Stress must be numeric.") from None
    converted = x + 273.15 if unit == "°C" else (x - 32) * 5 / 9 + 273.15 if unit == "°F" else x
    if not np.all(np.isfinite(converted)) or np.any(converted <= 0):
        raise ValueError(
            "Temperature must be above absolute zero; other stresses must be finite and greater than zero."
        )
    if (unit == "%RH" and np.any(x > 100)) or (unit == "RH fraction" and np.any(x > 1)):
        raise ValueError(
            "Humidity must be greater than zero and at most 100 %RH (1 as an RH fraction)."
        )
    return converted


def use_condition(result, view):
    first = float(stress_values(view["use_stress"], result.stress_unit))
    if result.stress_unit2 is None:
        return first
    return np.array([first, float(stress_values(view["use_stress2"], result.stress_unit2))])


def outside_test_region(data, view):
    if "Stress2" not in data:
        return not data.Stress.min() <= view["use_stress"] <= data.Stress.max()
    from scipy.spatial import Delaunay, QhullError

    points = data[["Stress", "Stress2"]].drop_duplicates().to_numpy()
    use = np.array([view["use_stress"], view["use_stress2"]])
    if np.any(np.all(np.isclose(points, use, rtol=1e-10, atol=1e-10), axis=1)):
        return False
    scale = np.maximum(np.ptp(points, axis=0), 1e-12)
    try:
        return bool(
            Delaunay((points - points.min(axis=0)) / scale).find_simplex(
                (use - points.min(axis=0)) / scale, tol=1e-10
            )
            < 0
        )
    except QhullError:
        return True


def validate_alt_data(frame, stress_unit="°C", stress_unit2=None):
    stresses = ["Stress", "Stress2"] if stress_unit2 is not None else ["Stress"]
    if not {"Time", "Status", *stresses}.issubset(frame.columns):
        raise ValueError("Include Time, Status, " + ", ".join(stresses) + " columns.")
    data = with_counts(frame)[["Time", "Status", *stresses, "Count"]].copy().reset_index(drop=True)
    if data.empty:
        raise ValueError("Add ALT observations or load the temperature example.")
    if len(data) > 10000:
        raise ValueError("Use at most 10,000 total observations.")
    for key in ["Time", *stresses]:
        data[key] = pd.to_numeric(data[key], errors="coerce")
        if not np.isfinite(data[key].to_numpy(dtype=float)).all():
            raise ValueError(f"{key} must be finite and numeric in every row.")
        data[key] = data[key].astype(float)
    if (data.Time <= 0).any():
        raise ValueError("ALT failure and censored times must be greater than zero.")
    stress_values(data.Stress, stress_unit)
    if stress_unit2 is not None:
        stress_values(data.Stress2, stress_unit2)
    data.Status = data.Status.astype(str).str.strip().str.lower().map(STATUS)
    if data.Status.isna().any():
        raise ValueError("Use Failed or Censored (1 = failed, 0 = censored) in every row.")
    data.Count = validated_counts(data)
    failed = data[data.Status == "Failed"]
    if any(failed[column].nunique() < 2 for column in stresses):
        raise ValueError("ALT needs observed failures at at least two distinct stress levels.")
    if stress_unit2 is not None and len(failed[stresses].drop_duplicates()) < 3:
        raise ValueError(
            "Dual-stress ALT needs at least three distinct stress pairs with failures."
        )
    if len(failed[["Time", *stresses]].drop_duplicates()) < (4 if stress_unit2 is not None else 3):
        minimum = "four" if stress_unit2 is not None else "three"
        raise ValueError(f"ALT needs at least {minimum} distinct failure time/stress combinations.")
    if not (failed.groupby(stresses).Time.nunique() >= 2).any():
        raise ValueError(
            "Include at least two different failure times at one stress level to estimate lifetime spread."
        )
    if not set(map(tuple, data[stresses].to_numpy())).issubset(
        set(map(tuple, failed[stresses].to_numpy()))
    ):
        # Upstream group diagnostics misalign censor-only levels. Reject the
        # unsupported input rather than drop it or assign it to another stress.
        raise ValueError(
            "This version requires at least one failure at every stress level, including levels with censored units. No rows were removed."
        )
    return data


def dual_example():
    rng = np.random.default_rng(855)
    rows = []
    for s1 in [70.0, 90.0, 110.0]:
        for s2 in [60.0, 85.0]:
            scale = 0.025 * np.exp(4200 / (s1 + 273.15)) * (s2 / 60) ** -1.7
            for t in scale * rng.weibull(2.3, 16):
                stop = scale * 1.1
                rows.append(
                    {
                        "Time": round(min(t, stop), 3),
                        "Status": "Failed" if t <= stop else "Censored",
                        "Stress": s1,
                        "Stress2": s2,
                        "Count": 1,
                    }
                )
    return pd.DataFrame(rows)


def alt_example():
    """Deterministic illustrative temperature test, with right censoring."""
    rng = np.random.default_rng(854)
    rows = []
    for stress in [70.0, 90.0, 110.0]:
        scale = 0.015 * np.exp(4200 / (stress + 273.15))
        times = scale * rng.weibull(2.2, 16)
        stop = scale * 1.15
        rows += [
            {
                "Time": round(min(t, stop), 3),
                "Status": "Failed" if t <= stop else "Censored",
                "Stress": stress,
                "Count": 1,
            }
            for t in times
        ]
    return pd.DataFrame(rows)


def expanded_alt(data, unit):
    values = np.repeat(data[["Time", "Stress"]].to_numpy(dtype=float), data.Count, axis=0)
    failed = np.repeat((data.Status == "Failed").to_numpy(), data.Count)
    stresses = stress_values(values[:, 1], unit)
    return values[failed, 0], values[~failed, 0], stresses[failed], stresses[~failed]


def original_parameters(params, relationship, family, time_scale, stress_scale, stress_scale2=None):
    """Undo normalization without changing the physical stress-life model."""
    if relationship == "Dual Exponential":
        values = [params[0] * stress_scale, params[1] * stress_scale2, params[2] * time_scale]
    elif relationship == "Power Exponential":
        values = [
            params[0] * stress_scale,
            params[1] * time_scale * anp.exp(-params[2] * anp.log(stress_scale2)),
            params[2],
        ]
    elif relationship == "Dual Power":
        values = [
            params[0]
            * time_scale
            * anp.exp(-params[1] * anp.log(stress_scale) - params[2] * anp.log(stress_scale2)),
            params[1],
            params[2],
        ]
    elif relationship == "Exponential":
        values = [params[0] * stress_scale, params[1] * time_scale]
    elif relationship == "Eyring":
        values = [params[0] * stress_scale, params[1] - anp.log(time_scale * stress_scale)]
    else:
        values = [params[0] * time_scale * anp.exp(-params[1] * anp.log(stress_scale)), params[1]]
    if family != "Exponential":
        values.append(params[-1] * time_scale if family == "Normal" else params[-1])
    return anp.array(values)


def original_diagnostics(
    frame, family, time_scale, stress_scale, unit, pairs=None, stress_scale2=None, unit2=None
):
    frame = frame.copy()
    stresses = (
        np.asarray(pairs)[:, 0] if pairs is not None else pd.to_numeric(frame["stress"])
    ) * stress_scale
    frame["stress"] = (
        stresses - 273.15
        if unit == "°C"
        else (stresses - 273.15) * 9 / 5 + 32
        if unit == "°F"
        else stresses
    )
    if pairs is not None:
        second = np.asarray(pairs)[:, 1] * stress_scale2
        frame.insert(
            1,
            "stress 2",
            second - 273.15
            if unit2 == "°C"
            else (second - 273.15) * 9 / 5 + 32
            if unit2 == "°F"
            else second,
        )
    for column in frame.columns:
        multiplier, offset = 1.0, 0.0
        if (
            "alpha" in column
            or "1/Lambda" in column
            or (family == "Normal" and ("mu" in column or "sigma" in column))
        ):
            multiplier = time_scale
        elif family == "Lognormal" and "mu" in column:
            offset = np.log(time_scale)
        # Shape-change columns contain percentages, not dimensioned estimates.
        if "change" not in column and (multiplier != 1 or offset != 0):
            frame[column] = frame[column].map(
                lambda v, multiplier=multiplier, offset=offset: (
                    float(v) * multiplier + offset if isinstance(v, (int, float, np.number)) else v
                )
            )
    return frame


@dataclass
class ALTModel:
    name: str
    parameters: dict
    covariance: object
    results: pd.DataFrame
    diagnostics: pd.DataFrame
    optimizer: str

    @property
    def family(self):
        return self.name.split(" / ")[0]

    @property
    def relationship(self):
        return self.name.split(" / ")[1]

    def loglife(self, stress):
        """Characteristic life and its log gradient in fitted parameter order."""
        s = np.asarray(stress, dtype=float)
        p = self.parameters
        dual = self.relationship in DUAL_RELATIONSHIPS
        g = np.zeros((s.shape[:-1] if dual else s.shape) + (len(p),))
        if dual:
            s1, s2 = s[..., 0], s[..., 1]
            if self.relationship == "Dual Exponential":
                value = np.log(p["c"]) + p["a"] / s1 + p["b"] / s2
                g[..., 0], g[..., 1], g[..., 2] = 1 / s1, 1 / s2, 1 / p["c"]
            elif self.relationship == "Power Exponential":
                value = np.log(p["c"]) + p["a"] / s1 + p["n"] * np.log(s2)
                g[..., 0], g[..., 1], g[..., 2] = 1 / s1, 1 / p["c"], np.log(s2)
            else:
                value = np.log(p["c"]) + p["m"] * np.log(s1) + p["n"] * np.log(s2)
                g[..., 0], g[..., 1], g[..., 2] = 1 / p["c"], np.log(s1), np.log(s2)
        elif self.relationship == "Exponential":
            value = np.log(p["b"]) + p["a"] / s
            g[..., 0], g[..., 1] = 1 / s, 1 / p["b"]
        elif self.relationship == "Eyring":
            value = p["a"] / s - p["c"] - np.log(s)
            g[..., 0], g[..., 1] = 1 / s, -1
        else:
            value = np.log(p["a"]) + p["n"] * np.log(s)
            g[..., 0], g[..., 1] = 1 / p["a"], np.log(s)
        return value, g

    def distribution(self, stress, confidence):
        loglife, gradient = self.loglife(stress)
        with np.errstate(over="ignore", under="ignore"):
            life = float(np.exp(loglife))
        if not np.isfinite(life) or life <= 0:
            raise ValueError(
                "Prediction exceeds numerical range at this stress. Choose a closer use condition."
            )
        p = self.parameters
        options = {}
        if self.covariance is not None:
            j = np.zeros((1 if self.family == "Exponential" else 2, len(p)))
            j[0] = gradient * (
                -1 / life
                if self.family == "Exponential"
                else 1
                if self.family == "Lognormal"
                else life
            )
            if len(j) == 2:
                j[1, -1] = 1
            cov = j @ self.covariance @ j.T
            if not np.all(np.isfinite(cov)):
                raise ValueError("Prediction uncertainty exceeds numerical range at this stress.")
            se = np.sqrt(np.maximum(np.diag(cov), 0))
            options["CI"] = confidence
            if self.family == "Exponential":
                options["Lambda_SE"] = se[0]
            else:
                first, second = ("alpha", "beta") if self.family == "Weibull" else ("mu", "sigma")
                options.update(
                    {
                        first + "_SE": se[0],
                        second + "_SE": se[1],
                        "Cov_" + first + "_" + second: cov[0, 1],
                    }
                )
        if self.family == "Weibull":
            return Distributions.Weibull_Distribution(alpha=life, beta=p["beta"], **options)
        if self.family == "Exponential":
            return Distributions.Exponential_Distribution(Lambda=1 / life, **options)
        cls = getattr(Distributions, self.family + "_Distribution")
        return cls(
            mu=float(loglife) if self.family == "Lognormal" else life, sigma=p["sigma"], **options
        )

    def quantile_bounds(self, stress, q, confidence):
        """Delta-method intervals propagate the full ALT parameter covariance."""
        loglife, g = self.loglife(stress)
        p = self.parameters
        additive = self.family == "Normal"
        if self.family == "Weibull":
            lh = np.log(-np.log1p(-q))
            value = loglife + lh / p["beta"]
            g[..., -1] = -lh / p["beta"] ** 2
        elif self.family == "Lognormal":
            value = loglife + p["sigma"] * norm.ppf(q)
            g[..., -1] = norm.ppf(q)
        elif additive:
            life = np.exp(loglife)
            value = life + p["sigma"] * norm.ppf(q)
            g *= np.expand_dims(life, -1)
            g[..., -1] = norm.ppf(q)
        else:
            value = loglife + np.log(-np.log1p(-q))
        with np.errstate(over="ignore", invalid="ignore"):
            point = value if additive else np.exp(value)
            if self.covariance is None:
                return np.full(np.shape(point), np.nan), point, np.full(np.shape(point), np.nan)
            variance = np.einsum("...i,ij,...j->...", g, self.covariance, g)
            width = norm.ppf((1 + confidence) / 2) * np.sqrt(np.maximum(variance, 0))
            lower, upper = value - width, value + width
            if not additive:
                lower, upper = np.exp(lower), np.exp(upper)
            return lower, point, upper


@dataclass
class ALTAnalysis:
    fits: dict
    comparison: pd.DataFrame
    notices: list
    confidence: float
    stress_unit: str
    workspace: str = "alt"
    stress_unit2: str | None = None


def fit_alt(
    data,
    models,
    confidence=0.95,
    stress_unit="°C",
    optimizer="Try all",
    stress_unit2=None,
    *,
    progress=None,
):
    dual = stress_unit2 is not None
    data = validate_alt_data(data, stress_unit, stress_unit2)
    if not models or any(name not in (DUAL_MODELS if dual else ALT_MODELS) for name in models):
        raise ValueError("Select at least one supported ALT model.")
    if not 0 < confidence < 1 or optimizer not in OPTIMIZERS:
        raise ValueError("Choose a valid confidence level and optimizer.")
    f, c, sf, sc = expanded_alt(data, stress_unit)
    time_scale = float(np.median(np.r_[f, c]))
    stress_scale = float(np.median(np.r_[sf, sc]))
    fn, cn, sfn, scn = f / time_scale, c / time_scale, sf / stress_scale, sc / stress_scale
    stress_scale2 = None
    likelihood_args = (fn, cn, sfn, scn)
    stress_kwargs = dict(failure_stress=sfn, right_censored_stress=scn)
    observed = np.unique(sf)
    if dual:
        second = stress_values(np.repeat(data.Stress2.to_numpy(), data.Count), stress_unit2)
        failed = np.repeat((data.Status == "Failed").to_numpy(), data.Count)
        sf2, sc2 = second[failed], second[~failed]
        stress_scale2 = float(np.median(second))
        sfn2, scn2 = sf2 / stress_scale2, sc2 / stress_scale2
        likelihood_args = (fn, cn, sfn, sfn2, scn, scn2)
        stress_kwargs = dict(
            failure_stress_1=sfn,
            failure_stress_2=sfn2,
            right_censored_stress_1=scn,
            right_censored_stress_2=scn2,
        )
        observed = np.unique(np.column_stack([sf, sf2]), axis=0)
    fits, rows, notices = {}, [], []
    with FIT_LOCK:
        for index, name in enumerate(models):
            if progress is not None:
                progress(index, name)
            output = io.StringIO()
            family, relationship = name.split(" / ")
            cls = getattr(ALT_fitters, f"Fit_{family}_{relationship.replace(' ', '_')}")
            keys = {
                "Exponential": ["a", "b"],
                "Eyring": ["a", "c"],
                "Power": ["a", "n"],
                "Dual Exponential": ["a", "b", "c"],
                "Power Exponential": ["a", "c", "n"],
                "Dual Power": ["c", "m", "n"],
            }[relationship]
            keys = keys + (
                ["beta"]
                if family == "Weibull"
                else ["sigma"]
                if family in ["Normal", "Lognormal"]
                else []
            )
            try:
                if dual:
                    x1 = np.log(sfn) if relationship == "Dual Power" else 1 / sfn
                    x2 = 1 / sfn2 if relationship == "Dual Exponential" else np.log(sfn2)
                    design = np.column_stack([x1, x2])
                    design = (design - design.mean(axis=0)) / design.std(axis=0)
                    if np.linalg.matrix_rank(np.column_stack([np.ones(len(fn)), design])) < 3:
                        raise ValueError(
                            "Stress effects cannot be separated for this model. Include independently varied stress pairs."
                        )
                with warnings.catch_warnings(record=True) as captured, redirect_stdout(output):
                    warnings.simplefilter("always")
                    warnings.filterwarnings(
                        "ignore",
                        message=r"Method (nelder-mead|powell) does not use gradient information.*",
                        category=RuntimeWarning,
                    )
                    # Optimizers probe invalid/overflowing trial parameters.
                    # Do not present those probes as warnings about the chosen
                    # fit. Validate its likelihood and covariance independently
                    # below, outside this narrowly scoped numerical context.
                    with np.errstate(all="ignore"):
                        fit = cls(
                            failures=fn,
                            right_censored=cn,
                            **stress_kwargs,
                            CI=confidence,
                            optimizer=OPTIMIZERS[optimizer],
                            print_results=False,
                            show_probability_plot=False,
                            show_life_stress_plot=False,
                        )
                    if not fit.success or not np.isfinite(fit.BIC):
                        raise ValueError(
                            "Optimizer did not converge; initial guesses were excluded."
                        )
                    params = np.array([getattr(fit, key) for key in keys], dtype=float)
                    if not np.isfinite(params).all():
                        raise ValueError("The fit returned non-finite parameters.")
                    try:
                        with np.errstate(all="raise"):
                            final_ll = float(cls.LL(params, *likelihood_args))
                        if not np.isfinite(final_ll) or not np.isclose(
                            final_ll, -fit.loglik, rtol=1e-7, atol=1e-7
                        ):
                            raise ValueError(
                                "The final likelihood is invalid or inconsistent; the fit was excluded."
                            )
                    except FloatingPointError:
                        raise ValueError(
                            "The final likelihood is numerically unstable; the fit was excluded."
                        ) from None
                    # Recover the full observed-information covariance. Scale
                    # coordinates before inversion to avoid mixing, e.g., a
                    # large activation coefficient with a tiny scale factor.
                    scales = np.maximum(np.abs(params), 1e-8)
                    cov = None
                    try:

                        def objective(z, cls=cls, scales=scales):
                            return cls.LL(z * scales, *likelihood_args)

                        with np.errstate(all="raise"):
                            info = np.asarray(hessian(objective)(params / scales))
                        info = (info + info.T) / 2
                        np.linalg.cholesky(info)
                        inverse = np.linalg.inv(info)
                        cov = scales[:, None] * inverse * scales[None, :]
                        if not np.isfinite(cov).all():
                            cov = None
                    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
                        pass

                    def transform(p, relationship=relationship, family=family):
                        return original_parameters(
                            p, relationship, family, time_scale, stress_scale, stress_scale2
                        )

                    original = np.asarray(transform(params))
                    if not np.isfinite(original).all():
                        raise ValueError(
                            "Model coefficients exceed numerical range in the entered units."
                        )
                    if cov is not None:
                        j = jacobian(transform)(params)
                        cov = j @ cov @ j.T
                        if not np.isfinite(cov).all():
                            cov = None
                    parameters = dict(zip(keys, original.tolist(), strict=False))
                    se = (
                        np.sqrt(np.maximum(np.diag(cov), 0))
                        if cov is not None
                        else np.full(len(params), np.nan)
                    )
                    z = norm.ppf((1 + confidence) / 2)
                    lower, upper = original - z * se, original + z * se
                    for i, key in enumerate(keys):
                        if (
                            key in ["beta", "sigma"]
                            or (key == "b" and relationship == "Exponential")
                            or (key == "a" and relationship == "Power")
                            or (key == "c" and dual)
                        ):
                            lower[i], upper[i] = (
                                original[i] * np.exp(-z * se[i] / original[i]),
                                original[i] * np.exp(z * se[i] / original[i]),
                            )
                    result_table = pd.DataFrame(
                        {
                            "Parameter": keys,
                            "Point Estimate": original,
                            "Standard Error": se,
                            "Lower CI": np.where(np.isfinite(lower), lower, np.nan),
                            "Upper CI": np.where(np.isfinite(upper), upper, np.nan),
                        }
                    )
                    if cov is None:
                        result_table[["Standard Error", "Lower CI", "Upper CI"]] = np.nan
                        notices.append(
                            f"{name}: confidence intervals unavailable; fitted covariance is singular or not positive definite."
                        )
                    pairs = getattr(fit, f"_{cls.__name__}__stresses_for_groups") if dual else None
                    model = ALTModel(
                        name,
                        parameters,
                        cov,
                        result_table,
                        original_diagnostics(
                            fit.change_of_parameters,
                            family,
                            time_scale,
                            stress_scale,
                            stress_unit,
                            pairs,
                            stress_scale2,
                            stress_unit2,
                        ),
                        fit.optimizer,
                    )
                    # Verify predictions at observed stresses before accepting.
                    for stress in observed:
                        model.distribution(stress, confidence)
                fits[name] = model
                correction = len(f) * np.log(time_scale)
                rows.append(
                    {
                        "Model": name,
                        "BIC": float(fit.BIC) + 2 * correction,
                        "AICc": pd.to_numeric(fit.AICc, errors="coerce") + 2 * correction,
                        "Log likelihood": float(fit.loglik) - correction,
                    }
                )
                messages = list(dict.fromkeys(str(w.message) for w in captured))
                printed = re.sub(r"\x1b\[[0-9;]*m", "", output.getvalue()).strip()
                if printed:
                    messages.append(printed)
                if messages:
                    notices.append(name + ": " + " · ".join(messages))
            except (
                ValueError,
                RuntimeError,
                FloatingPointError,
                np.linalg.LinAlgError,
                ZeroDivisionError,
                OverflowError,
            ) as exc:
                notices.append(f"{name} could not be fitted: {exc}")
    if progress is not None:
        progress(len(models), "Finishing calculation")
    if not fits:
        raise ValueError("No ALT models could be fitted. " + " ".join(notices))
    comparison = pd.DataFrame(rows).sort_values("BIC").reset_index(drop=True)
    comparison["Δ BIC"] = comparison.BIC - comparison.BIC.min()
    return ALTAnalysis(
        fits, comparison, notices, confidence, stress_unit, stress_unit2=stress_unit2
    )


def prediction_table(model, use_stress, confidence, quantiles):
    q = validate_quantiles(quantiles)
    stresses = np.broadcast_to(use_stress, (len(q),) + np.shape(use_stress))
    lower, point, upper = model.quantile_bounds(stresses, np.asarray(q), confidence)
    return pd.DataFrame(
        {
            "Quantile": q,
            "Lower Estimate": np.where(np.isfinite(lower), lower, np.nan),
            "Point Estimate": np.where(np.isfinite(point), point, np.nan),
            "Upper Estimate": np.where(np.isfinite(upper), upper, np.nan),
        }
    )


def stress_summary(model, data, unit, use_stress, confidence, unit2=None):
    rows = []
    use_loglife = model.loglife(use_stress)[0]
    for stress, group in data.groupby(
        ["Stress", "Stress2"] if unit2 is not None else "Stress", sort=True
    ):
        s = (
            np.array([stress_values(stress[0], unit), stress_values(stress[1], unit2)])
            if unit2 is not None
            else stress_values(float(stress), unit)
        )
        dist = model.distribution(s, confidence)
        with np.errstate(over="ignore"):
            af = np.exp(use_loglife - model.loglife(s)[0])
        labels = (
            {"Stress": stress[0], "Stress2": stress[1]} if unit2 is not None else {"Stress": stress}
        )
        rows.append(
            {
                **labels,
                "Failures": int(group.loc[group.Status == "Failed", "Count"].sum()),
                "Censored": int(group.loc[group.Status == "Censored", "Count"].sum()),
                "Median life": float(dist.quantile(0.5)),
                "Mean life": float(dist.mean),
                "Acceleration factor": float(af) if np.isfinite(af) else np.nan,
            }
        )
    return pd.DataFrame(rows)


def pack_alt(result):
    from snapshots import table

    return {
        "schema": 1,
        "workspace": "alt",
        "package_version": "0.9.0",
        "confidence": result.confidence,
        "stress_unit": result.stress_unit,
        "stress_unit2": result.stress_unit2,
        "notices": result.notices,
        "comparison": table(result.comparison),
        "fits": {
            name: {
                "parameters": m.parameters,
                "parameter_order": list(m.parameters),
                "covariance": None if m.covariance is None else m.covariance.tolist(),
                "results": table(m.results),
                "diagnostics": table(m.diagnostics),
                "optimizer": m.optimizer,
            }
            for name, m in result.fits.items()
        },
    }


def unpack_alt(payload):
    from snapshots import restore_table

    fits = {}
    for name, value in payload["fits"].items():
        if name not in ALT_MODELS + DUAL_MODELS:
            raise ValueError("Unsupported saved ALT model.")
        # JSON keys are sorted on disk; covariance requires the original order.
        params = {key: value["parameters"][key] for key in value["parameter_order"]}
        fits[name] = ALTModel(
            name,
            params,
            None if value["covariance"] is None else np.asarray(value["covariance"]),
            restore_table(value["results"]),
            restore_table(value["diagnostics"]),
            value["optimizer"],
        )
    return ALTAnalysis(
        fits,
        restore_table(payload["comparison"]),
        payload["notices"],
        payload["confidence"],
        payload["stress_unit"],
        stress_unit2=payload.get("stress_unit2"),
    )
