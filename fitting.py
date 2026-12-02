"""User-facing fitting choices and backward-compatible defaults."""

import math

FIT_DEFAULTS = {
    "method": "MLE",
    "optimizer": "Automatic",
    "force_beta": None,
    "normal_sigma": None,
    "lognormal_sigma": None,
}
METHODS = {
    "MLE": "Maximum likelihood",
    "LS": "Least squares (best X/Y)",
    "RRX": "Rank regression on X",
    "RRY": "Rank regression on Y",
}
OPTIMIZERS = {
    "Automatic": None,
    "Try all": "best",
    "TNC": "TNC",
    "L-BFGS-B": "L-BFGS-B",
    "Powell": "powell",
    "Nelder-Mead": "nelder-mead",
}


def validate_options(method, optimizer, constraints):
    if method not in METHODS or optimizer not in OPTIMIZERS:
        raise ValueError("Choose a supported fitting method and optimizer.")
    for label, value in constraints.items():
        if value is not None and (
            isinstance(value, bool) or not math.isfinite(value) or value <= 0
        ):
            raise ValueError(f"{label} must be a finite number greater than zero, or blank.")


def fit_description(fit):
    method = getattr(fit, "method", "Maximum Likelihood Estimation (MLE)")
    optimizer = getattr(fit, "optimizer", None)
    return f"{method}; {optimizer}" if optimizer else method
