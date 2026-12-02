"""NIST/SEMATECH Handbook 8.4.1.3, independently checked life-data cases.

https://www.itl.nist.gov/div898/handbook/apr/section4/apr413.htm
Use the HTML table: its first failure is 54 hours. The linked R script uses
55 hours and consequently has different expected results.
"""

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from analysis import fit_models

FAILURES = np.array([54, 187, 216, 240, 244, 335, 361, 373, 375, 386], dtype=float)


def nist_data(time_scale=1.0, *, grouped=False):
    times = np.append(FAILURES, [500] if grouped else [500] * 10)
    return pd.DataFrame(
        {
            "Time": times * time_scale,
            "Status": ["Failed"] * 10 + ["Censored"] * (len(times) - 10),
            "Count": [1] * 10 + ([10] if grouped else [1] * 10),
        }
    )


@pytest.mark.parametrize("grouped", [False, True])
def test_nist_censored_weibull_reference(grouped):
    fit = fit_models(nist_data(grouped=grouped), ["Weibull"]).fits["Weibull"]
    # Published rounded MLEs: eta=606.5280 h, beta=1.7208, loglik=-75.135.
    # Parameter tolerances allow the source's rounding and optimizer precision.
    assert fit.alpha == pytest.approx(606.5280, rel=2e-6)
    assert fit.beta == pytest.approx(1.7208, rel=3e-6)
    assert fit.loglik == pytest.approx(-75.135, abs=0.0005)


@pytest.mark.parametrize("time_scale", [1e-6, 1.0, 1e6])
@pytest.mark.parametrize("grouped", [False, True])
def test_nist_lognormal_reaches_likelihood_maximum_in_every_time_unit(time_scale, grouped):
    fit = fit_models(nist_data(time_scale, grouped=grouped), ["Lognormal"]).fits["Lognormal"]
    mu_hours = fit.mu - np.log(time_scale)
    z_failures = (np.log(FAILURES) - mu_hours) / fit.sigma
    z_censored = (np.log(500) - mu_hours) / fit.sigma
    mills = np.exp(norm.logpdf(z_censored) - norm.logsf(z_censored))
    # Independent score equations for ten failures and ten right-censored
    # observations. A successful optimizer flag alone does not ensure an MLE.
    score_mu = (z_failures.sum() + 10 * mills) / fit.sigma
    score_sigma = ((z_failures**2 - 1).sum() + 10 * z_censored * mills) / fit.sigma
    np.testing.assert_allclose([score_mu, score_sigma], 0, atol=1e-5)
    loglik_hours = (
        norm.logpdf(np.log(FAILURES), mu_hours, fit.sigma).sum()
        - np.log(FAILURES).sum()
        + 10 * norm.logsf(z_censored)
    )
    # NIST gives ordinary AIC=154.39, not small-sample-corrected AICc.
    assert 4 - 2 * loglik_hours == pytest.approx(154.39, abs=0.005)
    assert fit.loglik == pytest.approx(loglik_hours - 10 * np.log(time_scale), abs=1e-8)
    assert fit.loglik2 == pytest.approx(-2 * fit.loglik, abs=1e-8)
    assert fit.AICc == pytest.approx(4 - 2 * fit.loglik + 12 / 17, abs=1e-8)
    assert fit.BIC == pytest.approx(2 * np.log(20) - 2 * fit.loglik, abs=1e-8)
    # Independent solution of the above score equations gives B10=157.7789 h.
    # 1e-6 relative tolerance covers numerical rounding, not model uncertainty.
    assert fit.distribution.quantile(0.1) / time_scale == pytest.approx(157.7789246, rel=1e-6)
    assert fit.quantiles["Point Estimate"].iloc[0] / time_scale == pytest.approx(
        157.7789246, rel=1e-6
    )
    np.testing.assert_allclose(
        fit.goodness_of_fit.Value.to_numpy(dtype=float),
        [fit.loglik, fit.AICc, fit.BIC, fit.AD],
    )


@pytest.mark.parametrize("force_sigma", [None, 0.8])
def test_lognormal_parameter_uncertainty_and_bands_preserve_time_units(force_sigma):
    reference = fit_models(nist_data(), ["Lognormal"], lognormal_sigma=force_sigma).fits[
        "Lognormal"
    ]
    factor = 1e-6
    scaled = fit_models(nist_data(factor), ["Lognormal"], lognormal_sigma=force_sigma).fits[
        "Lognormal"
    ]
    for attr in ["mu", "mu_lower", "mu_upper"]:
        assert getattr(scaled, attr) - np.log(factor) == pytest.approx(
            getattr(reference, attr), abs=1e-7
        )
    for attr in ["sigma", "mu_SE", "sigma_SE", "Cov_mu_sigma"]:
        assert getattr(scaled, attr) == pytest.approx(getattr(reference, attr), abs=1e-7)
    np.testing.assert_allclose(
        scaled.quantiles.iloc[:, 1:].to_numpy() / factor,
        reference.quantiles.iloc[:, 1:].to_numpy(),
        rtol=1e-7,
    )
    for fit in [reference, scaled]:
        row = fit.results.set_index("Parameter").loc["Mu"]
        np.testing.assert_allclose(
            row.to_numpy(dtype=float), [fit.mu, fit.mu_SE, fit.mu_lower, fit.mu_upper]
        )
        np.testing.assert_allclose(
            fit.distribution.quantile(fit.quantiles.Quantile.to_numpy()),
            fit.quantiles["Point Estimate"],
        )
