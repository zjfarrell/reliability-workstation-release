import io
import json
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from reliability import Distributions as D
from scipy import stats
from test_app import analysis_app, by_label

from analysis import fit_models, sample_data
from life_diagnostics import (
    VIEWS,
    histogram_table,
    likelihood_chart,
    likelihood_surface,
    loglikelihood,
    probability_chart,
    probability_coordinates,
)
from life_diagnostics_ui import current_test
from life_gof import eligibility, run_tests, statistics
from projects import DEFAULT_VIEW, ProjectStore, fingerprint, frame_rows, now
from reports import build_report, static_chart
from snapshots import pack

DISTS = {
    "Weibull": D.Weibull_Distribution(alpha=4, beta=2),
    "Lognormal": D.Lognormal_Distribution(mu=1, sigma=0.5),
    "Normal": D.Normal_Distribution(mu=2, sigma=1),
    "Gamma": D.Gamma_Distribution(alpha=2, beta=3),
    "Exponential": D.Exponential_Distribution(Lambda=0.2),
    "Gumbel": D.Gumbel_Distribution(mu=2, sigma=1),
    "Loglogistic": D.Loglogistic_Distribution(alpha=4, beta=2),
    "Beta": D.Beta_Distribution(alpha=2, beta=3),
}


@pytest.mark.parametrize("name", list(DISTS))
def test_family_probability_quantiles_are_straight_on_own_scale(name):
    dist = DISTS[name]
    p = np.linspace(0.01, 0.99, 30)
    t = dist.quantile(p)
    x, y = probability_coordinates(name, dist, t, p)
    assert np.isfinite(x).all() and np.isfinite(y).all()
    linear = np.polyval(np.polyfit(x, y, 1), x)
    np.testing.assert_allclose(y, linear, rtol=1e-8, atol=1e-8)
    from life_diagnostics import frozen, parameters

    np.testing.assert_allclose(frozen(name, parameters(name, dist)).cdf(t), p, atol=1e-10)


def test_shifted_probability_scale_subtracts_threshold_and_retains_counted_ranks():
    dist = D.Weibull_Distribution(alpha=4, beta=2, gamma=10)
    result = SimpleNamespace(
        fits={"Weibull 3P": SimpleNamespace(distribution=dist)}, confidence=0.95
    )
    data = pd.DataFrame(
        {
            "Time": [11.0, 12.0, 13.0, 14.0],
            "Status": ["Failed", "Censored", "Failed", "Failed"],
            "Count": [2, 1, 2, 1],
        }
    )
    fig = probability_chart(result, "Weibull 3P", data, "hours", show_fitted_ci=False)
    assert len(fig.data[0].x) == 5
    np.testing.assert_allclose(fig.data[0].x, np.log(np.array([1, 1, 3, 3, 4])))
    assert "threshold" in fig.layout.xaxis.title.text


def test_km_histogram_area_tail_and_tied_censor_order():
    data = pd.DataFrame(
        {
            "Time": [1.0, 2.0, 2.0, 3.0],
            "Status": ["Failed", "Failed", "Censored", "Censored"],
            "Count": [1, 1, 1, 1],
        }
    )
    h, tail = histogram_table(data, 3)
    assert h["KM failure mass"].sum() == pytest.approx(0.5) and tail == pytest.approx(0.5)
    # The censor at 2 remains at risk for the tied failure: second mass is .25.
    np.testing.assert_allclose(h["KM failure mass"], [0, 0.25, 0.25])
    assert np.dot(h["KM density"], h["Bin end"] - h["Bin start"]) == pytest.approx(1 - tail)
    complete = data.assign(Status="Failed")
    h, tail = histogram_table(complete, 3)
    np.testing.assert_allclose(
        h["KM failure mass"], np.histogram(complete.Time, bins=[0, 1, 2, 3])[0] / 4
    )
    assert tail == 0


def test_censored_likelihood_matches_independent_weighted_weibull_and_contours():
    data = sample_data()
    data["Count"] = 1
    data.loc[0, "Count"] = 3
    p = {"alpha": 1500.0, "beta": 2.2}
    z = (data.Time / p["alpha"]) ** p["beta"]
    logpdf = np.log(p["beta"] / p["alpha"]) + (p["beta"] - 1) * np.log(data.Time / p["alpha"]) - z
    expected = np.sum(data.Count * np.where(data.Status == "Failed", logpdf, -z))
    assert loglikelihood("Weibull", p, data) == pytest.approx(expected)
    result = fit_models(data, ["Weibull", "Exponential"])
    keys, _grids, drop, _pars = likelihood_surface(result, "Weibull", data)
    assert (
        keys == ["alpha", "beta"]
        and drop.shape == (45, 45)
        and drop[22, 22] == pytest.approx(0, abs=1e-6)
    )
    assert np.all(drop[np.isfinite(drop)] >= 0)
    assert static_chart(likelihood_chart(result, "Weibull", data)).startswith(b"\x89PNG")
    assert len(likelihood_surface(result, "Exponential", data)[0]) == 1
    fixed = fit_models(data, ["Weibull"], force_beta=2)
    assert likelihood_surface(fixed, "Weibull", data)[0] == ["alpha"]


def test_ks_and_pearson_statistics_complete_and_censored_include_tail():
    f = np.array([0.2, 0.3, 0.8, 1.2, 2.0])
    d = stats.expon(scale=1)
    ks, _, _ = statistics(f, [], d)
    assert ks == pytest.approx(stats.kstest(f, d.cdf).statistic)
    f = np.linspace(0.05, 1.9, 40)
    c = np.full(10, 2.0)
    ks, chi, bins = statistics(f, c, d, 2.0)
    assert chi is not None and sum(row["Observed"] for row in bins) == 50
    assert sum(row["Expected"] for row in bins) == pytest.approx(50)
    assert all(row["Expected"] >= 5 for row in bins)
    assert ks >= abs(0.8 - d.cdf(2.0))


def test_bootstrap_reproducible_and_type_i_preserves_design():
    f = np.linspace(0.1, 3, 40)
    data = pd.DataFrame({"Time": f, "Status": "Failed"})
    a = run_tests("Exponential", data, {}, replicates=19, seed=123)
    b = run_tests("Exponential", data, {}, replicates=19, seed=123)
    assert a == b and a["design"] == "Uncensored"
    assert a["parameters"][1] == pytest.approx(np.mean(f))
    for t in a["tests"]:
        assert 1 / 20 <= t["Bootstrap p-value"] <= 1
    # Independent replay with analytic exponential MLE after every replicate.
    rng = np.random.default_rng(123)
    obs = stats.kstest(f, stats.expon(scale=np.mean(f)).cdf).statistic
    exceed = 0
    for _ in range(19):
        sim = rng.exponential(np.mean(f), len(f))
        exceed += stats.kstest(sim, stats.expon(scale=sim.mean()).cdf).statistic >= obs
    assert a["tests"][0]["Bootstrap p-value"] == pytest.approx((1 + exceed) / 20)
    data.loc[data.Time > 2, "Status"] = "Censored"
    data.loc[data.Time > 2, "Time"] = 2
    assert eligibility("Exponential", data, {}, "Not specified")
    censored = run_tests("Exponential", data, {}, "Common fixed end", 19, 123)
    assert censored["cutoff"] == 2 and censored["design"] == "Common fixed end"
    assert censored["parameters"][1] == pytest.approx(
        data.Time.sum() / (data.Status == "Failed").sum()
    )
    json.dumps(censored, allow_nan=False)
    data.loc[data.Status == "Censored", "Time"] = np.linspace(
        2, 3, (data.Status == "Censored").sum()
    )
    with pytest.raises(ValueError, match="identical"):
        run_tests("Exponential", data, {}, "Common fixed end", 19)


def test_bootstrap_rejects_unsupported_design_models_and_methods():
    d = sample_data()
    for name, settings, design in [
        ("Weibull 3P", {}, "Common fixed end"),
        ("Weibull", {"method": "LS"}, "Common fixed end"),
        ("Weibull", {}, "Not specified"),
    ]:
        with pytest.raises(ValueError):
            run_tests(name, d, settings, design, 19)


def test_saved_gof_restoration_reports_and_stale_detection(monkeypatch):
    data = pd.DataFrame({"Time": np.linspace(10, 900, 40), "Status": "Failed"})
    result = fit_models(data, ["Exponential"])
    s = {"unit": "hours", "models": ["Exponential"], "confidence": 95}
    key = fingerprint(frame_rows(data), s)
    payload = run_tests("Exponential", data, s, replicates=19)
    view = {
        **DEFAULT_VIEW,
        "selected": "Exponential",
        "plot_view": "Censor-aware histogram",
        "gof_replicates": 19,
    }
    view["gof_result"] = {
        "input_key": key,
        "model": "Exponential",
        "payload": payload,
        **{k: view[k] for k in ["gof_design", "gof_replicates", "gof_seed"]},
    }
    assert current_test(view, "Exponential", key) == payload
    assert current_test(view, "Weibull", key) is None
    assert current_test({**view, "gof_seed": 42}, "Exponential", key) is None
    monkeypatch.setattr(
        "life_gof.run_tests", lambda *a: pytest.fail("Reports must not rerun tests")
    )
    run = {
        "id": "diag-saved",
        "created_at": now(),
        "analysis_name": "Life diagnostics",
        "dataset_name": "Test",
        "settings": s,
        "view": view,
        "data": frame_rows(data),
        "data_hash": "abc",
        "notes": "",
        "result": pack(result),
    }
    html, pdf = build_report("Diagnostic report", [run])
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert (
        "Goodness-of-fit tests" in text
        and "Bootstrap p-value" in text
        and "Unresolved tail mass" in text
    )
    assert b"Fit quality" in html and "Fit quality" in text
    words = " ".join(text.split())
    assert "KS bootstrap p" in words and "not the probability the model is correct" in words


def test_ui_new_views_inputs_persist_without_refitting(monkeypatch):
    app = analysis_app(timeout=90)
    monkeypatch.setattr(
        "analysis.fit_models", lambda *a, **k: pytest.fail("Plot changes must not refit")
    )
    for view in VIEWS:
        by_label(app.selectbox, "Plot view").set_value(view).run()
        assert not app.exception and not app.error
    by_label(app.slider, "Parameter range").set_value(1.5).run()
    by_label(app.selectbox, "Plot view").set_value("Censor-aware histogram").run()
    by_label(app.number_input, "Histogram bins").set_value(8).run()
    assert by_label(app.button, "Run goodness-of-fit tests").disabled
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and by_label(reopened.number_input, "Histogram bins").value == 8
    by_label(reopened.selectbox, "Plot view").set_value("Likelihood contours").run()
    assert by_label(reopened.slider, "Parameter range").value == 1.5


@pytest.mark.parametrize("name", list(DISTS))
def test_all_base_families_bootstrap_with_common_fixed_end(name):
    t = np.asarray(DISTS[name].quantile(np.linspace(0.02, 0.98, 45)))
    cutoff = float(DISTS[name].quantile(0.8))
    data = pd.DataFrame(
        {"Time": np.minimum(t, cutoff), "Status": np.where(t > cutoff, "Censored", "Failed")}
    )
    r = run_tests(name, data, {}, "Common fixed end", 19, 123)
    assert r["tests"][0]["Status"] == "Calibrated"
    assert 0 < r["tests"][0]["Bootstrap p-value"] <= 1


def test_ui_runs_bootstrap_saves_and_reopens_without_simulating(monkeypatch):
    from projects import new_project, project_root

    data = sample_data()
    data.loc[data.Status == "Censored", "Time"] = 2100.0
    doc = new_project("Fixed-end life test", data)
    ProjectStore(project_root() / doc["id"]).save(doc, 0)
    app = analysis_app(timeout=90)
    by_label(app.button, "Run analysis →").click().run()
    by_label(app.selectbox, "Model to explore").set_value("Exponential").run()
    by_label(app.selectbox, "Censoring design").set_value("Common fixed end").run()
    assert not by_label(app.button, "Run goodness-of-fit tests").disabled
    by_label(app.button, "Run goodness-of-fit tests").click().run()
    assert not app.exception and not app.error
    saved = deepcopy(app.session_state.p_gof_result)
    assert saved["payload"]["replicates"] == 199
    store = ProjectStore(app.session_state.project_path)
    run = store.get_run(app.session_state.project_doc["analyses"][0]["last_run_id"])
    assert run["view"]["gof_result"] == saved
    monkeypatch.setattr(
        "life_diagnostics_ui.run_tests", lambda *a: pytest.fail("Reopening must not simulate")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and reopened.session_state.p_gof_result == saved
    by_label(reopened.selectbox, "Model to explore").set_value("Weibull").run()
    assert current_test({"gof_result": saved}, "Weibull", saved["input_key"]) is None
