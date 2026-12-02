import io
import json

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy import stats
from test_app import analysis_app, by_label, project_page

from analysis import distribution_values, fit_models, fitted_survival_bounds, sample_data
from life_plots import PLOT_VIEWS, life_chart
from models import DEFAULT_MODELS, MODEL_SPECS
from models import STANDARD_MODELS as MODELS
from projects import ProjectStore
from reports import build_report
from snapshots import pack, unpack

"""Cross-check model support, censoring likelihoods, persistence, and UI."""


@pytest.fixture(scope="module")
def fitted():
    regular = fit_models(sample_data(), [n for n in MODELS if n != "Beta"])
    beta_data = sample_data()
    beta_data["Time"] = beta_data.Time / 3000
    bounded = fit_models(beta_data, ["Beta"])
    return regular, bounded, beta_data


def scipy_dist(name, fit):
    family = MODEL_SPECS[name].family
    g = getattr(fit, "gamma", 0)
    if family == "Weibull":
        return stats.weibull_min(fit.beta, loc=g, scale=fit.alpha)
    if family == "Lognormal":
        return stats.lognorm(fit.sigma, loc=g, scale=np.exp(fit.mu))
    if family == "Exponential":
        return stats.expon(loc=g, scale=1 / fit.Lambda)
    if family == "Gamma":
        return stats.gamma(fit.beta, loc=g, scale=fit.alpha)
    if family == "Loglogistic":
        return stats.fisk(fit.beta, loc=g, scale=fit.alpha)
    if family == "Beta":
        return stats.beta(fit.alpha, fit.beta)
    return (stats.norm if family == "Normal" else stats.gumbel_l)(loc=fit.mu, scale=fit.sigma)


@pytest.mark.parametrize("name", list(MODELS))
def test_model_censored_likelihood_and_saved_curves_match_scipy(fitted, name):
    regular, bounded, beta_data = fitted
    result, data = (bounded, beta_data) if name == "Beta" else (regular, sample_data())
    fit = result.fits[name]
    independent = scipy_dist(name, fit)
    loglik = independent.logpdf(data.query("Status == 'Failed'").Time).sum()
    loglik += independent.logsf(data.query("Status == 'Censored'").Time).sum()
    assert fit.loglik == pytest.approx(loglik, rel=1e-8)
    assert fit.BIC == pytest.approx(
        MODEL_SPECS[name].count * np.log(len(data)) - 2 * loglik, rel=1e-8
    )
    restored = unpack(json.loads(json.dumps(pack(result), allow_nan=False)))
    dist = restored.fits[name].distribution
    x = (
        np.array([0.0, 0.1, 0.4, 0.9, 1.0, 1.5])
        if name == "Beta"
        else np.array([0.0, 100.0, 500.0, 1000.0, 2100.0])
    )
    for function in ["SF", "CDF", "PDF"]:
        actual = distribution_values(dist, x, function)
        np.testing.assert_allclose(
            actual, getattr(independent, function.lower())(x), rtol=1e-11, atol=1e-14
        )
    np.testing.assert_allclose(
        dist.quantile([0.1, 0.5, 0.9]), independent.ppf([0.1, 0.5, 0.9]), rtol=1e-11
    )
    np.testing.assert_allclose(
        fitted_survival_bounds(dist, x, 0.95),
        fitted_survival_bounds(fit.distribution, x, 0.95),
        equal_nan=True,
        rtol=1e-11,
    )
    pd.testing.assert_frame_equal(restored.fits[name].results, fit.results)
    for view in PLOT_VIEWS:
        chart = life_chart(
            restored, name, data, 0.4 if name == "Beta" else 1000.0, "hours", plot_view=view
        )
        if view == "Likelihood contours":
            assert any(t.name in {"Likelihood", "Log-likelihood drop"} for t in chart.data)
            for trace in chart.data:
                if trace.type == "contour":
                    assert not np.isinf(np.asarray(trace.z)).any()
        else:
            assert any(t.name == name for t in chart.data)
        assert not any(np.isinf(np.asarray(t.y)).any() for t in chart.data)
        assert chart.to_json()


def test_normal_fit_matches_closed_form_and_ci_at_zero_is_not_forced_to_one():
    data = sample_data().query("Status == 'Failed'")
    fit = fit_models(data, ["Normal"]).fits["Normal"]
    assert fit.mu == pytest.approx(data.Time.mean(), rel=1e-6)
    assert fit.sigma == pytest.approx(data.Time.std(ddof=0), rel=1e-6)
    low, high = fitted_survival_bounds(fit.distribution, [0.0], 0.95)
    point = fit.distribution.SF(xvals=0, show_plot=False)
    assert 0 < low[0] < point < high[0] < 1


def test_shifted_bounds_respect_threshold_and_scalar_hazard_is_safe(fitted):
    result = fitted[0]
    for name in ["Weibull 3P", "Exponential 2P"]:
        dist = result.fits[name].distribution
        assert dist.gamma > 0
        x = [0.0, dist.gamma / 2, dist.gamma, dist.gamma + 100]
        low, high = fitted_survival_bounds(dist, x, 0.95)
        np.testing.assert_array_equal(low[:3], 1)
        np.testing.assert_array_equal(high[:3], 1)
        for function in ["HF", "CHF"]:
            assert distribution_values(dist, 0.0, function) == 0
            assert distribution_values(dist, dist.gamma + 100, function) > 0
    threshold = result.fits["Exponential 2P"].results.query("Parameter == 'Gamma'").iloc[0]
    assert np.isnan(threshold["Lower CI"]) and np.isnan(threshold["Upper CI"])


def test_all_three_parameter_families_preserve_nonzero_thresholds_and_bands():
    data = sample_data()
    data["Time"] = data.Time + 5000
    result = fit_models(data, [n for n, s in MODEL_SPECS.items() if s.shifted and s.count == 3])
    restored = unpack(json.loads(json.dumps(pack(result), allow_nan=False)))
    assert len(result.fits) == 4
    for name, fit in result.fits.items():
        assert fit.gamma > 4000
        dist = restored.fits[name].distribution
        assert dist.gamma == fit.gamma
        x = np.array([0, 3000, 6000, 7000.0])
        np.testing.assert_allclose(
            distribution_values(dist, x), scipy_dist(name, fit).sf(x), rtol=1e-12
        )
        low, high = fitted_survival_bounds(dist, x, 0.95)
        np.testing.assert_array_equal(low[:2], 1)
        np.testing.assert_array_equal(high[:2], 1)
        assert np.all(low[2:] < distribution_values(dist, x[2:]))
        assert np.all(high[2:] > distribution_values(dist, x[2:]))
        np.testing.assert_allclose(
            [low, high], fitted_survival_bounds(fit.distribution, x, 0.95), rtol=1e-12
        )


@pytest.mark.parametrize("scale", [0.001, 1.0, 1e6])
def test_shifted_exponential_units_scores_and_rate(scale):
    data = sample_data()
    data["Time"] = data.Time * scale
    fit = fit_models(data, ["Exponential 2P"]).fits["Exponential 2P"]
    exposure = (data.Time - fit.gamma).sum()
    expected = (data.Status == "Failed").sum() / exposure
    assert fit.Lambda == pytest.approx(expected, rel=1e-5)
    independent = scipy_dist("Exponential 2P", fit)
    expected_loglik = independent.logpdf(data.query("Status == 'Failed'").Time).sum()
    expected_loglik += independent.logsf(data.query("Status == 'Censored'").Time).sum()
    assert fit.loglik == pytest.approx(expected_loglik, rel=1e-10)
    np.testing.assert_allclose(fit.quantiles["Point Estimate"], independent.ppf([0.1, 0.5, 0.9]))


@pytest.mark.parametrize("status", ["Failed", "Censored"])
def test_beta_rejects_endpoints_without_dropping_rows(status):
    data = sample_data()
    data["Time"] = data.Time / 3000
    data.loc[0, ["Time", "Status"]] = [1.0, status]
    before = data.copy(deep=True)
    result = fit_models(data, ["Beta", "Weibull"])
    assert list(result.fits) == ["Weibull"]
    assert "No rows were removed or rescaled" in result.notices[0]
    pd.testing.assert_frame_equal(data, before)
    with pytest.raises(ValueError, match="Beta requires"):
        fit_models(data, ["Beta"])


def test_three_parameter_models_require_three_distinct_failures():
    data = pd.DataFrame({"Time": [10.0, 10.0, 20.0, 30.0], "Status": ["Failed"] * 3 + ["Censored"]})
    result = fit_models(data, ["Weibull", "Weibull 3P"])
    assert list(result.fits) == ["Weibull"]
    assert "3 distinct failure times" in result.notices[0]


def test_beta_tail_probabilities_and_no_invented_ci(fitted):
    result, data = fitted[1:]
    dist = result.fits["Beta"].distribution
    assert distribution_values(dist, 1000) == 0
    assert distribution_values(dist, 1000, "CDF") == 1
    assert np.isnan(distribution_values(dist, 1.0, "HF"))
    for view in PLOT_VIEWS:
        chart = life_chart(
            result, "Beta", data, 1000, "fraction", plot_view=view, show_km=True, show_km_ci=True
        )
        assert not any(t.legendgroup == "fit_ci" for t in chart.data)
        assert not any(t.name == "Your target time" for t in chart.data)
        if view == "Likelihood contours":
            assert chart.layout.xaxis.title.text == "alpha"
            assert chart.layout.yaxis.title.text == "beta"
        elif view in {"Distribution probability", "Censor-aware histogram"}:
            assert all(np.max(np.asarray(t.x)) <= 1 for t in chart.data if len(t.x))
        else:
            assert max(chart.layout.xaxis.range) <= 1


def test_new_models_in_app_save_and_report_without_refitting(monkeypatch):
    app = analysis_app(timeout=60)
    assert by_label(app.multiselect, "Distributions to fit").value == DEFAULT_MODELS
    candidates = [n for n in MODELS if n != "Beta"]
    by_label(app.multiselect, "Distributions to fit").set_value(candidates).run()
    assert not app.metric
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception
    assert len(app.session_state.result.fits) == 12
    for model in candidates:
        by_label(app.selectbox, "Model to explore").select(model).run()
        assert not app.exception
        assert len(app.metric) == 3
    by_label(app.selectbox, "Model to explore").select("Weibull 3P").run()
    store = ProjectStore(app.session_state.project_path)
    run = store.get_run(app.session_state.project_doc["analyses"][0]["last_run_id"])
    html, pdf = build_report("All models", [run])
    assert b"hold the fitted threshold fixed" in html
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Weibull 3P" in text and "Exponential 2P" in text
    metrics = [m.value for m in app.metric]
    monkeypatch.setattr(
        "analysis.fit_models", lambda *a, **k: pytest.fail("Unexpected refit on reopen")
    )
    reopened = analysis_app(timeout=60)
    assert not reopened.exception
    assert by_label(reopened.selectbox, "Model to explore").value == "Weibull 3P"
    assert [m.value for m in reopened.metric] == metrics


def test_beta_app_fractional_data_metrics_and_report():
    app = analysis_app(timeout=60)
    by_label(app.text_area, "Failure times").set_value(".1 .2 .3 .4 .45 .5 .6")
    by_label(app.text_area, "Censored times (optional)").set_value(".65 .7 .8")
    by_label(app.button, "Use pasted data").click().run()
    by_label(app.multiselect, "Distributions to fit").set_value(["Beta"]).run()
    by_label(app.selectbox, "Time unit").select("fraction").run()
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception
    assert app.metric[0].value == "0.0%"  # Previous target 1000 is outside support.
    by_label(app.number_input, "Estimate survival at (fraction)").set_value(0.5).run()
    assert not app.exception
    assert app.metric[0].value not in {"0.0%", "100.0%"}
    assert by_label(app.toggle, "Fitted curve CI").disabled
    assert not by_label(app.toggle, "Kaplan–Meier CI").disabled
    project_page(app, "Reports")
    by_label(app.button, "Generate report").click().run()
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception
    assert not app.error
