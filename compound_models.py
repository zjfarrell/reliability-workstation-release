"""Stable evaluation and exact numerical quantiles for two-Weibull models.

Parameter estimation remains in reliability. This adapter avoids the upstream
compound distributions' precomputed quantile grid and preserves tail hazards.
"""

import numpy as np
from scipy.optimize import brentq
from scipy.special import logsumexp
from scipy.stats import weibull_min


class CompoundWeibull:
    gamma = 0

    def __init__(self, *, kind, alpha_1, beta_1, alpha_2, beta_2, proportion_1=None):
        if kind not in {"Mixture", "CR"}:
            raise ValueError("Unknown compound Weibull model.")
        params = [alpha_1, beta_1, alpha_2, beta_2]
        if not np.all(np.isfinite(params)) or np.any(np.asarray(params) <= 0):
            raise ValueError("Component scales and shapes must be finite and positive.")
        if kind == "Mixture" and (proportion_1 is None or not 0 < proportion_1 < 1):
            raise ValueError("Mixture proportion must be strictly between 0 and 1.")
        self.kind, self.name = kind, f"Weibull {kind}"
        self.alpha_1, self.beta_1, self.alpha_2, self.beta_2 = map(float, params)
        self.proportion_1 = proportion_1
        self.components = [weibull_min(beta_1, scale=alpha_1), weibull_min(beta_2, scale=alpha_2)]

    def values(self, times, function):
        t = np.asarray(times, dtype=float)
        with np.errstate(all="ignore"):
            logsf = np.asarray([c.logsf(t) for c in self.components])
            if self.kind == "Mixture":
                weights = np.log([self.proportion_1, 1 - self.proportion_1])
                weights = weights.reshape((2,) + (1,) * t.ndim)
                survival_log = logsumexp(logsf + weights, axis=0)
            else:
                survival_log = logsf.sum(axis=0)
            survival_log = np.where(t <= 0, 0.0, survival_log)
            if function in {"SF", "CDF", "CHF"}:
                result = {
                    "SF": lambda: np.exp(survival_log),
                    "CDF": lambda: -np.expm1(survival_log),
                    "CHF": lambda: -survival_log,
                }[function]()
                return float(result) if t.ndim == 0 else result
            # Avoid subtracting enormous, almost equal log PDF/SF values in
            # the tail. Mixture hazards use survivor-population weights.
            positive = np.maximum(t, 0)
            hazards = np.asarray(
                [
                    b / a * (positive / a) ** (b - 1)
                    for a, b in [(self.alpha_1, self.beta_1), (self.alpha_2, self.beta_2)]
                ]
            )
            if self.kind == "Mixture":
                conditional = np.exp(logsf + weights - survival_log)
                hazard = np.where(conditional == 0, 0, conditional * hazards).sum(axis=0)
            else:
                hazard = hazards.sum(axis=0)
            hazard = np.where(t < 0, 0, hazard)
            density_log = np.log(hazard) + survival_log
            result = {
                "SF": lambda: np.exp(survival_log),
                "CDF": lambda: -np.expm1(survival_log),
                "CHF": lambda: -survival_log,
                "PDF": lambda: np.exp(density_log),
                "HF": lambda: hazard,
            }[function]()
        return float(result) if t.ndim == 0 else result

    def SF(self, xvals, show_plot=False):
        return self.values(xvals, "SF")

    def CDF(self, xvals, show_plot=False):
        return self.values(xvals, "CDF")

    def PDF(self, xvals, show_plot=False):
        return self.values(xvals, "PDF")

    def HF(self, xvals, show_plot=False):
        return self.values(xvals, "HF")

    def CHF(self, xvals, show_plot=False):
        return self.values(xvals, "CHF")

    def quantile(self, q):
        probabilities = np.asarray(q, dtype=float)
        if np.any(~np.isfinite(probabilities)) or np.any((probabilities < 0) | (probabilities > 1)):
            raise ValueError("Quantiles must be between 0 and 1.")

        def solve(p):
            if p == 0:
                return 0.0
            if p == 1:
                return np.inf
            # Both component p-quantiles bound the mixture quantile. For CR,
            # the smaller one is already an upper bound. Solve in scaled units.
            bound = (max if self.kind == "Mixture" else min)(c.ppf(p) for c in self.components)
            target = -np.log1p(-p)
            return bound * brentq(lambda u: self.CHF(bound * u) - target, 0, 1 + 1e-12, xtol=1e-14)

        values = np.array([solve(p) for p in probabilities.flat]).reshape(probabilities.shape)
        return float(values) if probabilities.ndim == 0 else values
