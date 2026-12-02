"""Refitted parametric-bootstrap KS and Pearson tests for standard life families."""

import warnings
from itertools import pairwise

import numpy as np
from scipy import stats

from life_data import event_times

NOTES = [
    "KS and Pearson chi-squared statistics are calibrated by a seeded parametric bootstrap, refitting the same distribution and fixed parameters in every replicate. Diagnostic MLE uses SciPy; its parameter estimates are recorded separately from the selected library fit. p=(1+number of bootstrap statistics >= observed)/(B+1). Monte Carlo uncertainty is reported. A large p-value does not prove fit, and testing multiple candidate families is not adjusted for selection.",
    "Censored tests require a user-confirmed common independently fixed stopping time (Type I). Simulated lifetimes are subjected to that same cutoff before refitting. All censored rows must share that time and no failure may exceed it. Mixed or unknown censoring designs are not inferred. KS uses the empirical failure fraction through the cutoff; Pearson includes the censored tail category, merging it into the final failure bin when its expected count is below five.",
    "Pearson bins have fitted equal expected failure mass, with at least five expected observations per bin. Boundaries are recomputed after each bootstrap fit. These bootstrap p-values do not use a naive chi-square degrees-of-freedom correction. Sparse data can make Pearson unavailable while KS remains available. Any failed bootstrap fit aborts calibration rather than discarding difficult samples.",
    "Current tests support the eight unshifted standard continuous families, with MLE and supported fixed shape/spread values. Estimated thresholds, mixtures and zero-inflated/defective models are not calibrated here. Rounded timestamps and repeated times violate the ideal continuous sampling assumption; results should be interpreted accordingly.",
    "Reference: https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.goodness_of_fit.html (refitted Monte Carlo calibration).",
]
FAMILIES = {
    "Weibull": stats.weibull_min,
    "Lognormal": stats.lognorm,
    "Exponential": stats.expon,
    "Gamma": stats.gamma,
    "Normal": stats.norm,
    "Gumbel": stats.gumbel_l,
    "Loglogistic": stats.fisk,
    "Beta": stats.beta,
}


def current_test(view, name, key):
    saved = view.get("gof_result")
    if not saved or saved.get("input_key") != key or saved.get("model") != name:
        return None
    if any(saved.get(k) != view.get(k) for k in ["gof_design", "gof_replicates", "gof_seed"]):
        return None
    return saved["payload"]


def eligibility(name, data, settings, design):
    if name not in FAMILIES:
        return "Tests currently require an unshifted standard distribution."
    if settings.get("method", "MLE") != "MLE":
        return "Select MLE and run the analysis before testing goodness of fit."
    f, c = event_times(data)
    if len(c):
        if design != "Common fixed end":
            return "Confirm a common fixed stopping time to calibrate censored tests."
        if not np.all(c == c[0]) or max(f) > c[0]:
            return "Common fixed-end testing requires identical censor times and no later failures."
    if len(f) < 3:
        return "At least three failures are required."
    return None


def estimate(name, f, c, settings):
    if not len(f):
        raise ValueError(
            "A bootstrap sample has no failures; calibration is unavailable for this dataset."
        )
    kwargs = {}
    dist = FAMILIES[name]
    if name in {"Weibull", "Lognormal", "Exponential", "Gamma", "Loglogistic", "Beta"}:
        kwargs["floc"] = 0.0
    if name == "Beta":
        kwargs["fscale"] = 1.0
    if name == "Weibull" and settings.get("force_beta") is not None:
        kwargs["f0"] = settings["force_beta"]
    if name == "Normal" and settings.get("normal_sigma") is not None:
        kwargs["fscale"] = settings["normal_sigma"]
    if name == "Lognormal" and settings.get("lognormal_sigma") is not None:
        kwargs["f0"] = settings["lognormal_sigma"]
    if name == "Exponential":
        params = (0.0, float((f.sum() + c.sum()) / len(f)))
    else:
        sample = stats.CensoredData(uncensored=f, right=c) if len(c) else f
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            params = dist.fit(sample, **kwargs)
    fitted = dist(*params)
    if (
        not np.isfinite(params).all()
        or params[-1] <= 0
        or not np.isfinite(fitted.logpdf(f)).all()
        or not np.isfinite(fitted.logsf(c)).all()
    ):
        raise ValueError("A diagnostic MLE fit was not finite; no p-value was calculated.")
    return fitted, [float(p) for p in params]


def statistics(f, c, dist, cutoff=None):
    n = len(f) + len(c)
    x = np.sort(f)
    p = dist.cdf(x)
    ks = (
        float(
            max(
                np.max(np.abs(p - np.arange(len(x)) / n)),
                np.max(np.abs(p - np.arange(1, len(x) + 1) / n)),
            )
        )
        if len(x)
        else 0.0
    )
    if cutoff is not None:
        ks = max(ks, abs(len(x) / n - float(dist.cdf(cutoff))))
    mass = 1.0 if cutoff is None else float(dist.cdf(cutoff))
    k = min(10, int(np.floor(n * mass / 5)))
    if k < 2:
        return ks, None, []
    probs = np.linspace(0, mass, k + 1)
    edges = dist.ppf(probs)
    edges[0] = -np.inf
    if cutoff is None:
        edges[-1] = np.inf
    else:
        edges[-1] = cutoff
    obs = np.histogram(x, edges)[0].astype(float)
    expected = np.full(k, n * mass / k)
    labels = [
        [float(a) if np.isfinite(a) else None, float(b) if np.isfinite(b) else None]
        for a, b in pairwise(edges)
    ]
    if cutoff is not None:
        tail = n * (1 - mass)
        if tail < 5:
            obs[-1] += len(c)
            expected[-1] += tail
            labels[-1][1] = None
        else:
            obs = np.r_[obs, len(c)]
            expected = np.r_[expected, tail]
            labels.append([cutoff, None])
    pearson = float(np.sum((obs - expected) ** 2 / expected))
    rows = [
        {"Lower": a, "Upper": b, "Observed": int(o), "Expected": float(e)}
        for (a, b), o, e in zip(labels, obs, expected, strict=False)
    ]
    return ks, pearson, rows


def run_tests(name, data, settings, design="Not specified", replicates=199, seed=1729):
    reason = eligibility(name, data, settings, design)
    if reason:
        raise ValueError(reason)
    if (
        isinstance(replicates, bool)
        or int(replicates) != replicates
        or not 19 <= replicates <= 1999
    ):
        raise ValueError("Use 19 to 1999 bootstrap replicates.")
    if isinstance(seed, bool) or int(seed) != seed or not 0 <= seed <= 2**32 - 1:
        raise ValueError("Use a nonnegative 32-bit seed.")
    f, c = event_times(data)
    cutoff = float(c[0]) if len(c) else None
    observed, params = estimate(name, f, c, settings)
    ks, chi, bins = statistics(f, c, observed, cutoff)
    rng = np.random.default_rng(seed)
    exceeds = np.zeros(2, dtype=int)
    chi_available = chi is not None
    for _ in range(int(replicates)):
        sample = observed.rvs(size=len(f) + len(c), random_state=rng)
        fail = sample if cutoff is None else sample[sample <= cutoff]
        cens = np.array([]) if cutoff is None else np.full(np.sum(sample > cutoff), cutoff)
        fitted, _ = estimate(name, fail, cens, settings)
        a, b, _ = statistics(fail, cens, fitted, cutoff)
        if not np.isfinite(a):
            raise ValueError("A bootstrap statistic was not finite; no p-value was calculated.")
        exceeds[0] += a >= ks
        if b is None:
            chi_available = False
        elif chi is not None:
            exceeds[1] += b >= chi
    rows = []
    for i, (label, value) in enumerate([("Kolmogorov–Smirnov", ks), ("Pearson chi-squared", chi)]):
        available = i == 0 or chi_available
        p = float((1 + exceeds[i]) / (replicates + 1)) if available else None
        rows.append(
            {
                "Test": label,
                "Statistic": value,
                "Bootstrap p-value": p,
                "Monte Carlo SE": float(np.sqrt(p * (1 - p) / (replicates + 1)))
                if p is not None
                else None,
                "Status": "Calibrated"
                if available
                else "Insufficient expected bin counts in data or bootstrap",
            }
        )
    return {
        "model": name,
        "design": "Uncensored" if cutoff is None else "Common fixed end",
        "cutoff": cutoff,
        "replicates": int(replicates),
        "seed": int(seed),
        "parameters": params,
        "parameter_order": "SciPy shape parameter(s), loc, scale",
        "tests": rows,
        "bins": bins,
        "notes": NOTES
        + (
            [
                "Repeated times: continuous-distribution calibration assumes timestamps are not rounded."
            ]
            if len(np.unique(np.r_[f, c])) < len(f) + len(c) and len(np.unique(f)) < len(f)
            else []
        ),
    }
