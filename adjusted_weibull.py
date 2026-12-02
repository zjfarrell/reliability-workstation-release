"""Weibull DS/ZI population probabilities, including atoms at zero and infinity."""

import numpy as np
import pandas as pd
from scipy.stats import weibull_min


class AdjustedWeibull:
    name = "DSZI"
    gamma = 0

    def __init__(self, *, alpha, beta, DS=1.0, ZI=0.0):
        if (
            not np.all(np.isfinite([alpha, beta, DS, ZI]))
            or alpha <= 0
            or beta <= 0
            or not 0 <= ZI < DS <= 1
        ):
            raise ValueError("Require positive Weibull scale/shape and 0 ≤ ZI < DS ≤ 1.")
        self.alpha, self.beta, self.DS, self.ZI = map(float, [alpha, beta, DS, ZI])
        self.base = weibull_min(self.beta, scale=self.alpha)

    def values(self, times, function):
        t = np.asarray(times, dtype=float)
        with np.errstate(all="ignore"):
            h = (np.maximum(t, 0) / self.alpha) ** self.beta
            log_continuous_sf = np.log(self.DS - self.ZI) - h
            logsf = np.logaddexp(np.log1p(-self.DS), log_continuous_sf)
            hazard = self.beta / self.alpha * (np.maximum(t, 0) / self.alpha) ** (self.beta - 1)
            if self.DS < 1:
                hazard *= np.exp(log_continuous_sf - logsf)
            values = {
                "SF": lambda: np.exp(logsf),
                "CDF": lambda: self.ZI + (self.DS - self.ZI) * (-np.expm1(-h)),
                "CHF": lambda: -logsf,
                "PDF": lambda: (self.DS - self.ZI) * self.base.pdf(t),
                "HF": lambda: hazard,
            }[function]()
            values = np.where(t < 0, 1.0 if function == "SF" else 0.0, values)
            # A probability mass cannot be represented as an ordinary density
            # or continuous hazard at zero. Show a gap, with an explicit label.
            if self.ZI > 0 and function in {"PDF", "HF"}:
                values = np.where(t == 0, np.nan, values)
        return float(values) if t.ndim == 0 else values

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
        p = np.asarray(q, dtype=float)
        if np.any(~np.isfinite(p)) or np.any((p < 0) | (p > 1)):
            raise ValueError("Quantiles must be between 0 and 1.")
        with np.errstate(all="ignore"):
            value = self.alpha * (-np.log1p(-(p - self.ZI) / (self.DS - self.ZI))) ** (
                1 / self.beta
            )
        value = np.where(p <= self.ZI, 0.0, np.where(p >= self.DS, np.inf, value))
        return float(value) if p.ndim == 0 else value


def life_status(value):
    return (
        "Not reached"
        if np.isposinf(value)
        else "Unavailable"
        if not np.isfinite(value)
        else "At time zero"
        if value == 0
        else "Finite"
    )


def life_label(value):
    return (
        life_status(value)
        if not np.isfinite(value)
        else f"{value:.4g}"
        if abs(value) < 1
        else f"{value:,.1f}"
    )


def quantile_table(distribution, q=(0.1, 0.5, 0.9)):
    values = distribution.quantile(q)
    return pd.DataFrame(
        {
            "Quantile": q,
            "Lower Estimate": np.nan,
            "Point Estimate": np.where(np.isfinite(values), values, np.nan),
            "Upper Estimate": np.nan,
            "Status": [life_status(v) for v in values],
        }
    )
