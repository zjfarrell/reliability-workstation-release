import io
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from reliability.Distributions import Exponential_Distribution, Normal_Distribution
from test_app import analysis_app, by_label, project_page

from analysis import fit_models, fitted_survival_bounds, sample_data
from diagnostics import diagnostic_chart
from fitting import FIT_DEFAULTS
from life_data import grouped_example
from models import STANDARD_MODELS as MODELS
from projects import ProjectStore, fingerprint, frame_rows
from reports import build_report
from snapshots import pack, unpack


@pytest.mark.parametrize("method", ["LS", "RRX", "RRY"])
def test_every_standard_model_accepts_least_squares_and_records_actual_method(method):
    data = sample_data()
    data.Time /= 3000
    result = fit_models(data, list(MODELS), method=method)
    assert set(result.fits) == set(MODELS)
    assert not result.notices
    restored = unpack(pack(result))
    for name, fit in result.fits.items():
        assert "Least Squares" in fit.method
        assert fit.optimizer is None
        assert restored.fits[name].method == fit.method
        assert restored.fits[name].optimizer is None
    assert "NLLS" in result.fits["Gamma"].method
    assert ("RRX" if method == "LS" else method) in result.fits["Weibull"].method


@pytest.mark.parametrize("method", ["RRX", "RRY"])
def test_weibull_rank_regression_matches_independent_linear_regression(method):
    times = np.array([10.0, 20.0, 35.0, 50.0, 80.0, 130.0])
    data = pd.DataFrame({"Time": times, "Status": "Failed"})
    p = (np.arange(1, len(times) + 1) - 0.3) / (len(times) + 0.4)
    x, y = np.log(times), np.log(-np.log1p(-p))
    if method == "RRY":
        beta, intercept = np.polyfit(x, y, 1)
        alpha = np.exp(-intercept / beta)
    else:
        slope, intercept = np.polyfit(y, x, 1)
        beta, alpha = 1 / slope, np.exp(intercept)
    fit = fit_models(data, ["Weibull"], method=method).fits["Weibull"]
    assert fit.beta == pytest.approx(beta)
    assert fit.alpha == pytest.approx(alpha)


@pytest.mark.parametrize("method", ["MLE", "LS", "RRX", "RRY"])
def test_fixed_shapes_are_honored_and_survive_snapshot(method):
    result = fit_models(
        sample_data(),
        ["Weibull", "Normal", "Lognormal"],
        method=method,
        force_beta=2,
        normal_sigma=500,
        lognormal_sigma=0.8,
    )
    assert result.fits["Weibull"].beta == 2
    assert result.fits["Normal"].sigma == 500
    assert result.fits["Lognormal"].sigma == 0.8
    restored = unpack(pack(result))
    for name in result.fits:
        np.testing.assert_allclose(
            fitted_survival_bounds(result.fits[name].distribution, [500, 1000, 2000], 0.95),
            fitted_survival_bounds(restored.fits[name].distribution, [500, 1000, 2000], 0.95),
        )


@pytest.mark.parametrize("optimizer", ["TNC", "L-BFGS-B", "Powell", "Nelder-Mead", "Try all"])
def test_optimizer_choice_and_grouped_try_all_honor_likelihood(optimizer):
    result = fit_models(grouped_example(), ["Weibull"], optimizer=optimizer)
    fit = result.fits["Weibull"]
    assert fit.optimizer.lower() in (
        [optimizer.lower()]
        if optimizer != "Try all"
        else ["tnc", "l-bfgs-b", "powell", "nelder-mead"]
    )
    failures = grouped_example().query("Status == 'Failed'")
    failures.Count.sum()
    # Independently evaluate the counted likelihood at the returned parameters.
    data = grouped_example()
    h = (data.Time / fit.alpha) ** fit.beta
    logpdf = np.log(fit.beta / fit.alpha) + (fit.beta - 1) * np.log(data.Time / fit.alpha) - h
    expected = np.sum(data.Count * np.where(data.Status == "Failed", logpdf, -h))
    assert fit.loglik == pytest.approx(expected)
    assert fit.BIC == pytest.approx(-2 * expected + 2 * np.log(data.Count.sum()))
    if optimizer == "Try all":
        assert fit.data_method == "Expanded counts"
        automatic = fit_models(data, ["Weibull"]).fits["Weibull"]
        assert fit.loglik >= automatic.loglik - 1e-6


@pytest.mark.parametrize(
    "options",
    [
        {"method": "bad"},
        {"optimizer": "bad"},
        {"force_beta": 0},
        {"normal_sigma": -1},
        {"lognormal_sigma": np.inf},
    ],
)
def test_invalid_fit_options_rejected(options):
    with pytest.raises(ValueError):
        fit_models(sample_data(), ["Weibull"], **options)


def test_diagnostics_match_known_exponential_quantiles_and_censor_adjusted_ranks():
    p = (np.arange(1, 7) - 0.3) / 6.4
    times = -np.log1p(-p) / 0.2
    data = pd.DataFrame({"Time": times, "Status": "Failed"})
    result = SimpleNamespace(
        fits={"Exponential": SimpleNamespace(distribution=Exponential_Distribution(Lambda=0.2))}
    )
    for view in ["Q–Q", "P–P"]:
        fig = diagnostic_chart(result, "Exponential", data, "hours", view)
        np.testing.assert_allclose(fig.data[0].x, fig.data[0].y)
        assert len(fig.data) == 2
    # Three failures with a suspension before the second failure. Independently
    # adjusted ranks: 1, 1 + (5-1)/(1+2), then previous + (5-previous)/2.
    data = pd.DataFrame(
        {"Time": [1.0, 2.0, 3.0, 4.0], "Status": ["Failed", "Censored", "Failed", "Failed"]}
    )
    ranks = np.array([1, 1 + 4 / 3, 1 + 4 / 3 + (5 - (1 + 4 / 3)) / 2])
    fig = diagnostic_chart(result, "Exponential", data, "hours", "P–P")
    np.testing.assert_allclose(fig.data[0].x, (ranks - 0.3) / 4.4)
    np.testing.assert_allclose(fig.data[0].y, -np.expm1(-0.2 * np.array([1, 3, 4])))


def test_parametric_diagnostics_include_negative_reference_support_and_model_identity():
    result = SimpleNamespace(
        fits={
            "Normal": SimpleNamespace(distribution=Normal_Distribution(mu=1, sigma=3)),
            "Exponential": SimpleNamespace(distribution=Exponential_Distribution(Lambda=0.2)),
        }
    )
    q = np.linspace(0.001, 0.999, 201)
    for view in ["Q–Q", "P–P"]:
        fig = diagnostic_chart(result, "Exponential", sample_data(), "hours", view, "Normal", True)
        normal, exponential = fig.data[:2]
        np.testing.assert_allclose(normal.x, normal.y, atol=1e-14)
        if view == "P–P":
            x = result.fits["Normal"].distribution.quantile(q)
            np.testing.assert_allclose(exponential.y, -np.expm1(-0.2 * np.maximum(x, 0)))
        else:
            np.testing.assert_allclose(exponential.y, -np.log1p(-q) / 0.2)


def test_new_defaults_keep_old_input_fingerprint():
    rows = frame_rows(sample_data())
    old = {"unit": "hours", "models": ["Weibull"], "confidence": 95}
    assert fingerprint(rows, old) == fingerprint(rows, {**old, **FIT_DEFAULTS})
    assert fingerprint(rows, old) != fingerprint(rows, {**old, **FIT_DEFAULTS, "method": "LS"})


def test_options_and_diagnostic_reference_autosave_reopen_report_and_restore(monkeypatch):
    app = analysis_app(timeout=60)
    by_label(app.selectbox, "Fitting method").select("RRY").run()
    assert not app.metric
    assert by_label(app.selectbox, "Optimizer").disabled
    by_label(app.number_input, "Fixed Weibull shape β").set_value(2).run()
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception and not app.error
    assert app.session_state.result.fits["Weibull"].beta == 2
    by_label(app.selectbox, "Plot view").select("Q–Q").run()
    by_label(app.selectbox, "Reference").select("Lognormal").run()
    assert not app.exception
    store = ProjectStore(app.session_state.project_path)
    run = store.get_run(app.session_state.project_doc["analyses"][0]["last_run_id"])
    html, pdf = build_report("Diagnostics", [run])
    assert b"RRY" in html and b"fixed at 2" in html and b"Diagnostic reference: Lognormal" in html
    assert "RRY" in "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    monkeypatch.setattr("analysis.fit_models", lambda *a, **k: pytest.fail("Unexpected refit"))
    reopened = analysis_app(timeout=60)
    assert not reopened.exception and len(reopened.metric) == 3
    assert by_label(reopened.selectbox, "Fitting method").value == "RRY"
    assert by_label(reopened.number_input, "Fixed Weibull shape β").value == 2
    assert by_label(reopened.selectbox, "Reference").value == "Lognormal"
    # Hide the reference widget for one rerun; its saved preference must survive.
    by_label(reopened.selectbox, "Plot view").select("Survival").run()
    by_label(reopened.selectbox, "Plot view").select("P–P").run()
    assert by_label(reopened.selectbox, "Reference").value == "Lognormal"
    by_label(reopened.selectbox, "Fitting method").select("MLE").run()
    assert not reopened.metric
    project_page(reopened, "Reports")
    by_label(reopened.button, "Restore run inputs").click().run()
    assert not reopened.exception and len(reopened.metric) == 3
    assert by_label(reopened.selectbox, "Fitting method").value == "RRY"
