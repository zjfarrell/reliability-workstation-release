"""Reproduce the two 10,000-unit demo datasets without using the fitter."""

import numpy as np
import pandas as pd


def observed(times: np.ndarray, cutoff: float) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Time": np.round(np.minimum(times, cutoff), 6),
            "Status": np.where(times <= cutoff, "Failed", "Censored"),
            "Count": 1,
        }
    )


def clean_weibull() -> pd.DataFrame:
    rng = np.random.default_rng(20261004)
    return observed(5000 * rng.weibull(1.8, 10000), 7000)


def mixed_populations() -> pd.DataFrame:
    rng = np.random.default_rng(20261006)
    times = np.r_[900 * rng.weibull(3.0, 3500), 6000 * rng.weibull(4.0, 6500)]
    rng.shuffle(times)
    contaminated = rng.choice(len(times), 50, replace=False)
    times[contaminated] = rng.uniform(2, 25, 50)
    return observed(times, 4000)
