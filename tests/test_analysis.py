import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm, weibull_min

from analysis import fit_models, fitted_survival_bounds, sample_data, survival_chart, validate_data
from models import DEFAULT_MODELS as MODELS


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf"), "bad", None])
def test_reject_invalid_times(value):
    frame = sample_data().astype({"Time": object})
    frame.loc[2, "Time"] = value
    with pytest.raises(ValueError, match=r"row.*3"):
        validate_data(frame)


def test_status_normalization_preserves_censoring():
    frame = pd.DataFrame(
        {"Time": [1, 2, 3, 4, 5, 6], "Status": [1, "f", " failure ", 0, "Suspended", "C"]}
    )
    result = validate_data(frame)
    assert result.Status.tolist() == ["Failed"] * 3 + ["Censored"] * 3
    assert result.Time.tolist() == [1, 2, 3, 4, 5, 6]


def test_unknown_status_is_not_silently_counted_as_failure():
    frame = sample_data()
    frame.loc[0, "Status"] = "running?"
    with pytest.raises(ValueError, match="Unrecognized status"):
        validate_data(frame)


@pytest.mark.parametrize(
    "frame,message",
    [
        (pd.DataFrame({"Time": [], "Status": []}), "Add your observations"),
        (pd.DataFrame({"Time": [1, 2, 3], "Status": ["Censored"] * 3}), "at least 3"),
        (pd.DataFrame({"Time": [1, 1, 1], "Status": ["Failed"] * 3}), "different values"),
    ],
)
def test_unfittable_data_is_explained(frame, message):
    with pytest.raises(ValueError, match=message):
        validate_data(frame)


@pytest.mark.parametrize("time_scale", [0.001, 1, 1e6])
def test_exponential_censored_mle_matches_total_exposure_formula(time_scale):
    data = sample_data()
    data["Time"] = data.Time * time_scale
    fitted = fit_models(data, ["Exponential"]).fits["Exponential"]
    expected_rate = (data.Status == "Failed").sum() / data.Time.sum()
    assert fitted.Lambda == pytest.approx(expected_rate, rel=1e-5)
    assert fitted.distribution.SF(xvals=1000, show_plot=False) == pytest.approx(
        np.exp(-expected_rate * 1000), rel=1e-5
    )
    failure_count = (data.Status == "Failed").sum()
    expected_loglik = failure_count * np.log(expected_rate) - expected_rate * data.Time.sum()
    assert fitted.loglik == pytest.approx(expected_loglik, rel=1e-7)
    assert fitted.BIC == pytest.approx(np.log(len(data)) - 2 * expected_loglik, rel=1e-7)
    assert fitted.quantiles["Point Estimate"].iloc[0] == pytest.approx(
        -np.log(0.9) / expected_rate, rel=1e-5
    )
    assert fitted.results["Point Estimate"].iloc[0] == pytest.approx(expected_rate, rel=1e-5)


def test_weibull_matches_independent_scipy_fit_for_complete_data():
    data = sample_data().query('Status == "Failed"')
    fit = fit_models(data, ["Weibull"]).fits["Weibull"]
    shape, _, scale = weibull_min.fit(data.Time, floc=0)
    assert fit.alpha == pytest.approx(scale, rel=1e-4)
    assert fit.beta == pytest.approx(shape, rel=1e-4)


def test_all_models_produce_ordered_quantiles_and_valid_survival():
    data = sample_data()
    result = fit_models(data, list(MODELS))
    assert len(result.fits) == 4
    assert result.comparison.BIC.is_monotonic_increasing
    assert result.comparison["Δ BIC"].iloc[0] == 0
    for fit in result.fits.values():
        assert (
            fit.distribution.quantile(0.1)
            < fit.distribution.quantile(0.5)
            < fit.distribution.quantile(0.9)
        )
        assert float(fit.distribution.SF(xvals=0, show_plot=False)) == pytest.approx(1)
        q = fit.quantiles
        assert (q["Lower Estimate"] <= q["Point Estimate"]).all()
        assert (q["Point Estimate"] <= q["Upper Estimate"]).all()
    chart = survival_chart(result, "Weibull", data, 1000, "hours", show_all=True)
    assert set(MODELS).issubset({trace.name for trace in chart.data})
    assert chart.data[-1].y[0] == pytest.approx(
        result.fits["Weibull"].distribution.SF(xvals=1000, show_plot=False)
    )


def test_kaplan_meier_censoring_matches_hand_calculation():
    data = pd.DataFrame(
        {"Time": [1, 2, 3, 4], "Status": ["Failed", "Censored", "Failed", "Failed"]}
    )
    result = fit_models(data, ["Exponential"])
    # At t=1 survival is 3/4; censor at t=2 leaves it unchanged;
    # at t=3 one of two at-risk units fails, giving (3/4)*(1/2).
    assert result.empirical.KM.tolist() == pytest.approx([0.75, 0.75, 0.375, 0])


def test_weibull_band_matches_covariance_based_reliability_bounds():
    result = fit_models(sample_data(), ["Weibull"])
    fit = result.fits["Weibull"]
    times = np.array([250.0, 500.0, 1000.0, 2000.0])
    log_ratio = np.log(times / fit.alpha)
    se = np.sqrt(
        (fit.beta / fit.alpha * fit.alpha_SE) ** 2
        + (log_ratio * fit.beta_SE) ** 2
        - 2 * fit.beta / fit.alpha * log_ratio * fit.Cov_alpha_beta
    )
    z = norm.ppf(0.975)
    expected_lower = np.exp(-np.exp(fit.beta * log_ratio + z * se))
    expected_upper = np.exp(-np.exp(fit.beta * log_ratio - z * se))
    lower, upper = fitted_survival_bounds(fit.distribution, times, 0.95)
    np.testing.assert_allclose(lower, expected_lower)
    np.testing.assert_allclose(upper, expected_upper)


@pytest.mark.parametrize("model", list(MODELS))
def test_fitted_bands_contain_curve_and_widen_with_confidence(model):
    dist = fit_models(sample_data(), [model]).fits[model].distribution
    times = np.array([0.0, 500.0, 1000.0, 1500.0, 2100.0])
    point = dist.SF(xvals=times, show_plot=False)
    low90, high90 = fitted_survival_bounds(dist, times, 0.9)
    low99, high99 = fitted_survival_bounds(dist, times, 0.99)
    assert np.isfinite([low90, high90, low99, high99]).all()
    assert np.all((0 <= low99) & (low99 <= low90) & (low90 <= point))
    assert np.all((point <= high90) & (high90 <= high99) & (high99 <= 1))
    assert low90[0] == high90[0] == 1


def test_chart_keeps_all_observation_times_and_independent_overlays():
    data = sample_data()
    # Include a tied failure and tied censoring times to ensure none are dropped.
    data.loc[1, "Time"] = data.loc[0, "Time"]
    result = fit_models(data, ["Weibull"])
    chart = survival_chart(result, "Weibull", data, 1000, "hours")
    traces = {trace.name: trace for trace in chart.data}
    assert "Weibull 95% CI" in traces
    assert not any("Kaplan" in (name or "") for name in traces)
    np.testing.assert_array_equal(
        traces["Failures"].x, sorted(data.loc[data.Status == "Failed", "Time"])
    )
    np.testing.assert_array_equal(traces["Censored"].x, data.loc[data.Status == "Censored", "Time"])
    assert np.all(np.asarray(traces["Censored"].y) < 0)
    assert len(set(traces["Failures"].y)) > 1
    for km, ci in [(True, False), (False, True), (True, True)]:
        fig = survival_chart(
            result,
            "Weibull",
            data,
            1000,
            "hours",
            show_points=False,
            show_fitted_ci=False,
            show_km=km,
            show_km_ci=ci,
        )
        names = {trace.name for trace in fig.data}
        assert ("Kaplan–Meier" in names) == km
        assert ("Kaplan–Meier 95% CI" in names) == ci
        assert "Weibull 95% CI" not in names
        assert "Failures" not in names and "Censored" not in names


def test_numerically_saturated_tails_do_not_remove_central_bounds():
    dist = fit_models(sample_data(), ["Lognormal"]).fits["Lognormal"].distribution
    lower, upper = fitted_survival_bounds(dist, [0, 1, 1000, 1e12], 0.95)
    assert lower[0] == upper[0] == 1
    assert 0 < lower[2] < upper[2] < 1
    assert np.isnan(lower[1]) and np.isnan(upper[1])
