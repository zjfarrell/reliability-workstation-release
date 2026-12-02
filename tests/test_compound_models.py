import io
import json

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy import stats
from test_app import analysis_app, by_label

from analysis import distribution_values, fit_models, fitted_survival_bounds, sample_data
from compound_models import CompoundWeibull
from life_data import event_times
from life_plots import CURVE_VIEWS, PLOT_VIEWS, life_chart
from models import MODEL_SPECS, MODELS
from projects import ProjectStore, import_project_archive
from reports import build_report
from snapshots import pack, unpack

NAMES = ["Weibull mixture", "Weibull competing risks"]


def counted_sample(name):
    rng = np.random.default_rng(28)
    if name == NAMES[0]:
        times = np.r_[120 * rng.weibull(2.2, 35), 650 * rng.weibull(6, 65)]
    else:
        times = np.minimum(600 * rng.weibull(1.3, 100), 550 * rng.weibull(8, 100))
    return pd.DataFrame(
        {
            "Time": np.minimum(times, 650),
            "Status": np.where(times > 650, "Censored", "Failed"),
            "Count": 2,
        }
    )


@pytest.fixture(scope="module")
def fitted():
    return {
        name: (counted_sample(name), fit_models(counted_sample(name), [name], optimizer="Try all"))
        for name in NAMES
    }


@pytest.mark.parametrize("kind", ["Mixture", "CR"])
def test_analytic_curves_and_quantiles_match_independent_formulas(kind):
    dist = CompoundWeibull(
        kind=kind, alpha_1=100, beta_1=1.4, alpha_2=400, beta_2=3, proportion_1=0.3
    )
    a, b = stats.weibull_min(1.4, scale=100), stats.weibull_min(3, scale=400)
    t = np.array([0.0, 1.0, 50.0, 100.0, 250.0, 500.0])
    if kind == "Mixture":
        survival = 0.3 * a.sf(t) + 0.7 * b.sf(t)
        density = 0.3 * a.pdf(t) + 0.7 * b.pdf(t)
    else:
        survival = a.sf(t) * b.sf(t)
        density = a.pdf(t) * b.sf(t) + b.pdf(t) * a.sf(t)
    for function, expected in [
        ("SF", survival),
        ("CDF", 1 - survival),
        ("PDF", density),
        ("HF", density / survival),
        ("CHF", -np.log(survival)),
    ]:
        np.testing.assert_allclose(distribution_values(dist, t, function), expected, atol=1e-14)
        assert distribution_values(dist, 100.0, function) == pytest.approx(expected[3])
    q = np.array([1e-6, 0.001, 0.1, 0.5, 0.9, 0.999, 1 - 1e-10])
    x = dist.quantile(q)
    independent_cdf = 1 - (
        0.3 * a.sf(x) + 0.7 * b.sf(x) if kind == "Mixture" else a.sf(x) * b.sf(x)
    )
    np.testing.assert_allclose(independent_cdf, q, atol=1e-13)
    assert dist.quantile(0) == 0 and np.isinf(dist.quantile(1))
    assert dist.SF(-1) == 1 and dist.PDF(-1) == 0
    # Hazards remain valid after survival probabilities underflow.
    t = 1e12
    h1, h2 = 1.4 / 100 * (t / 100) ** 0.4, 3 / 400 * (t / 400) ** 2
    assert dist.HF(t) == pytest.approx(h1 if kind == "Mixture" else h1 + h2)


@pytest.mark.parametrize("name", NAMES)
def test_censored_counted_likelihood_and_snapshots(fitted, name):
    data, result = fitted[name]
    fit = result.fits[name]
    assert fit.data_method == "Expanded counts"
    assert fit.method == "Maximum Likelihood Estimation (MLE)"
    assert fit.optimizer is not None
    a = stats.weibull_min(fit.beta_1, scale=fit.alpha_1)
    b = stats.weibull_min(fit.beta_2, scale=fit.alpha_2)
    f, c = event_times(data)
    if name == NAMES[0]:
        p = fit.proportion_1
        loglik = (
            np.log(p * a.pdf(f) + (1 - p) * b.pdf(f)).sum()
            + np.log(p * a.sf(c) + (1 - p) * b.sf(c)).sum()
        )
    else:
        loglik = (
            np.log(a.pdf(f) * b.sf(f) + b.pdf(f) * a.sf(f)).sum()
            + a.logsf(c).sum()
            + b.logsf(c).sum()
        )
    assert fit.loglik == pytest.approx(loglik, rel=1e-10)
    assert fit.BIC == pytest.approx(
        -2 * loglik + MODEL_SPECS[name].count * np.log(data.Count.sum())
    )
    restored = unpack(json.loads(json.dumps(pack(result), allow_nan=False)))
    np.testing.assert_allclose(
        restored.fits[name].distribution.quantile([0.1, 0.5, 0.9]), fit.quantiles["Point Estimate"]
    )
    pd.testing.assert_frame_equal(restored.fits[name].results, fit.results)
    assert fit.quantiles[["Lower Estimate", "Upper Estimate"]].isna().all().all()
    assert np.isnan(fitted_survival_bounds(fit.distribution, [10, 100, 500], 0.95)).all()
    for view in PLOT_VIEWS:
        chart = life_chart(
            restored,
            name,
            data,
            300,
            "hours",
            plot_view=view,
            show_components=True,
            show_fitted_ci=True,
            show_km=True,
            show_km_ci=True,
        )
        assert not any(t.legendgroup == "fit_ci" for t in chart.data)
        assert all(not np.isinf(np.asarray(t.y)).any() for t in chart.data)
        if view in CURVE_VIEWS:
            assert (
                sum(
                    "Population" in (t.name or "") or "Mechanism" in (t.name or "")
                    for t in chart.data
                )
                == 2
            )
        assert chart.to_json()


@pytest.mark.parametrize("method", ["LS", "RRX", "RRY"])
def test_mle_only_models_are_not_silently_fitted_with_another_method(method):
    result = fit_models(sample_data(), ["Weibull"] + NAMES, method=method)
    assert list(result.fits) == ["Weibull"]
    assert sum("requires maximum likelihood" in n for n in result.notices) == 2
    with pytest.raises(ValueError, match="requires maximum likelihood"):
        fit_models(sample_data(), NAMES, method=method)


def test_minimum_data_and_failed_optimizer_are_reported(monkeypatch):
    small = pd.DataFrame({"Time": [10.0, 20.0, 30.0], "Status": "Failed"})
    with pytest.raises(ValueError, match="4 distinct failure"):
        fit_models(small, NAMES)
    actual = MODELS[NAMES[0]]

    def fail(**kwargs):
        fit = actual(**kwargs)
        fit.optimizer = None
        return fit

    monkeypatch.setitem(MODELS, NAMES[0], fail)
    result = fit_models(sample_data(), ["Weibull", NAMES[0]])
    assert list(result.fits) == ["Weibull"]
    assert any("did not converge" in n for n in result.notices)


def test_singular_hessian_does_not_show_zero_width_intervals(monkeypatch):
    actual = MODELS[NAMES[1]]

    def singular(**kwargs):
        fit = actual(**kwargs)
        print("Confidence interval estimates of the parameters could not be obtained.")  # noqa: T201 - imitates the library
        fit.results["Standard Error"] = 0.0
        fit.results["Lower CI"] = fit.results["Point Estimate"]
        fit.results["Upper CI"] = fit.results["Point Estimate"]
        return fit

    monkeypatch.setitem(MODELS, NAMES[1], singular)
    fit = fit_models(sample_data(), [NAMES[1]]).fits[NAMES[1]]
    assert fit.results[["Standard Error", "Lower CI", "Upper CI"]].isna().all().all()


def test_compound_models_app_reports_and_portable_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    by_label(app.multiselect, "Distributions to fit").set_value(["Weibull"] + NAMES).run()
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception and not app.error
    assert set(app.session_state.result.fits) == {"Weibull", *NAMES}
    for name in NAMES:
        by_label(app.selectbox, "Model to explore").select(name).run()
        by_label(app.toggle, "Show components").set_value(True).run()
        assert not app.exception and len(app.metric) == 3
        assert by_label(app.toggle, "Fitted curve CI").disabled
        assert not by_label(app.toggle, "Kaplan–Meier CI").disabled
        store = ProjectStore(app.session_state.project_path)
        run = store.get_run(app.session_state.project_doc["analyses"][0]["last_run_id"])
        assert run["view"]["show_components"]
        html, pdf = build_report("Two components", [run])
        assert name.encode() in html and b"confidence intervals are unavailable" in html
        text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
        assert "Alpha 1" in text and "Beta 2" in text
    by_label(app.selectbox, "Plot view").select("P–P").run()
    by_label(app.selectbox, "Reference").select(NAMES[0]).run()
    assert not app.exception
    before = [m.value for m in app.metric]
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run["id"]) == run
    monkeypatch.setattr("analysis.fit_models", lambda *a, **k: pytest.fail("Unexpected refit"))
    reopened = analysis_app(timeout=90)
    assert not reopened.exception
    assert [m.value for m in reopened.metric] == before
    assert by_label(reopened.selectbox, "Reference").value == NAMES[0]
    assert by_label(reopened.toggle, "Show components").disabled
