import io
import json

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.stats import weibull_min
from test_app import analysis_app, by_label

from adjusted_weibull import AdjustedWeibull, quantile_table
from analysis import fit_models, fitted_survival_bounds, sample_data, validate_data
from diagnostics import diagnostic_chart
from life_data import event_times
from life_plots import PLOT_VIEWS, life_chart
from models import MODEL_SPECS, MODELS
from projects import ProjectStore, import_project_archive
from reports import build_report
from snapshots import pack, unpack

NAMES = ["Weibull DS", "Weibull ZI", "Weibull DSZI"]


def data_with_zeros():
    return pd.DataFrame(
        {
            "Time": [0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 200.0],
            "Status": ["Failed"] * 6 + ["Censored"],
            "Count": [2, 1, 1, 1, 1, 1, 10],
        }
    )


@pytest.fixture(scope="module")
def fitted():
    data = data_with_zeros()
    positive = data.loc[data.Time > 0].copy()
    return {
        **{n: (data, r) for n in NAMES[1:] for r in [fit_models(data, [n])]},
        NAMES[0]: (positive, fit_models(positive, [NAMES[0]])),
    }


@pytest.mark.parametrize("ds,zi", [(0.4, 0), (1, 0.2), (0.65, 0.2), (1, 0)])
def test_population_probabilities_quantiles_and_atoms(ds, zi):
    d = AdjustedWeibull(alpha=100, beta=2, DS=ds, ZI=zi)
    x = np.array([0.0, 1.0, 30.0, 100.0, 300.0, 1e8])
    base = weibull_min(2, scale=100)
    expected_sf = 1 - ds + (ds - zi) * base.sf(x)
    np.testing.assert_allclose(d.SF(x), expected_sf, atol=1e-14)
    np.testing.assert_allclose(d.CDF(x), zi + (ds - zi) * base.cdf(x), atol=1e-14)
    np.testing.assert_allclose(d.PDF(x[1:]), (ds - zi) * base.pdf(x[1:]), atol=1e-14)
    assert d.CDF(-1) == 0 and d.SF(-1) == 1
    assert d.quantile(0) == 0
    assert np.isinf(d.quantile(ds)) and np.isinf(d.quantile(1))
    p = np.linspace(zi + 0.001 * (ds - zi), ds - 0.001 * (ds - zi), 9)
    expected = 100 * (-np.log1p(-(p - zi) / (ds - zi))) ** 0.5
    np.testing.assert_allclose(d.quantile(p), expected)
    np.testing.assert_allclose(d.CDF(d.quantile(p)), p)
    if zi:
        assert d.quantile(zi) == 0 and d.quantile(zi / 2) == 0
        assert np.isnan(d.HF(0)) and np.isnan(d.PDF(0))
    else:
        assert d.HF(0) == 0
    assert d.HF(1e8) == pytest.approx(0 if ds < 1 else 2 / 100 * (1e8 / 100))
    assert d.CHF(1e8) == pytest.approx(
        -np.log1p(-ds) if ds < 1 else (1e8 / 100) ** 2 - np.log1p(-zi)
    )


@pytest.mark.parametrize("name", NAMES)
def test_censored_counted_likelihood_and_reopen(fitted, name):
    data, result = fitted[name]
    fit = result.fits[name]
    d = fit.distribution
    f, c = event_times(data)
    positive = f[f > 0]
    base = weibull_min(d.beta, scale=d.alpha)
    ll = np.sum(np.log(d.DS - d.ZI) + base.logpdf(positive))
    ll += np.log(1 - d.DS + (d.DS - d.ZI) * base.sf(c)).sum()
    if (f == 0).any():
        ll += (f == 0).sum() * np.log(d.ZI)
    assert fit.loglik == pytest.approx(ll, rel=1e-8)
    assert fit.BIC == pytest.approx(-2 * ll + MODEL_SPECS[name].count * np.log(data.Count.sum()))
    assert d.ZI == pytest.approx((f == 0).sum() / data.Count.sum(), abs=1e-5)
    assert fit.data_method == "Expanded counts"
    restored = unpack(json.loads(json.dumps(pack(result), allow_nan=False)))
    dr = restored.fits[name].distribution
    np.testing.assert_allclose(dr.quantile([0.1, 0.5, 0.9]), d.quantile([0.1, 0.5, 0.9]))
    assert restored.fits[name].quantiles.Status.tolist() == fit.quantiles.Status.tolist()
    assert np.isnan(fitted_survival_bounds(dr, [0, 10, 100], 0.95)).all()
    assert not MODEL_SPECS[name].shifted
    for view in PLOT_VIEWS:
        chart = life_chart(
            restored,
            name,
            data,
            0,
            "hours",
            plot_view=view,
            show_km=True,
            show_km_ci=True,
            show_fitted_ci=True,
        )
        assert chart.to_json()
        assert not any(t.legendgroup == "fit_ci" for t in chart.data)
        assert not any(np.isinf(np.asarray(t.y)).any() for t in chart.data)
        if view == "Weibull probability":
            assert all(np.all(np.asarray(t.x) > 0) for t in chart.data)
            if d.ZI:
                assert any("2 zero-time failures" in a.text for a in chart.layout.annotations)
        if view == "Survival" and d.ZI:
            km = next(t for t in chart.data if t.name == "Kaplan–Meier")
            last_zero = np.flatnonzero(np.asarray(km.x) == 0)[-1]
            assert km.y[last_zero] == pytest.approx(1 - 2 / 17)
        # Parametric diagnostics against the same model must lie on y=x,
        # including a jump at zero and omitting infinite quantiles.
        if view in ["Q–Q", "P–P"]:
            same = diagnostic_chart(restored, name, data, "hours", view, name)
            np.testing.assert_allclose(same.data[0].x, same.data[0].y, atol=1e-12)


def test_zero_times_are_preserved_and_incompatible_models_rejected():
    data = data_with_zeros()
    before = data.copy(deep=True)
    validated = validate_data(data)
    assert validated.Time.iloc[0] == 0 and validated.Count.iloc[0] == 2
    result = fit_models(data, list(MODELS))
    assert set(result.fits) == set(NAMES[1:])
    assert sum("No rows were removed" in n for n in result.notices) == len(MODELS) - 2
    pd.testing.assert_frame_equal(data, before)
    data.loc[0, "Status"] = "Censored"
    with pytest.raises(ValueError, match="Censored times must be greater than zero"):
        validate_data(data)
    data = pd.DataFrame({"Time": [0, 0, 10], "Status": "Failed"})
    with pytest.raises(ValueError, match="two distinct positive"):
        validate_data(data)


@pytest.mark.parametrize("method", ["LS", "RRX", "RRY"])
def test_adjusted_models_require_mle(method):
    with pytest.raises(ValueError, match="requires maximum likelihood"):
        fit_models(sample_data(), NAMES, method=method)


def test_no_finite_quantiles_have_explicit_status():
    d = AdjustedWeibull(alpha=100, beta=2, DS=0.4, ZI=0.2)
    table = quantile_table(d)
    assert table.Status.tolist() == ["At time zero", "Not reached", "Not reached"]
    assert table["Point Estimate"].iloc[0] == 0
    assert table["Point Estimate"].iloc[1:].isna().all()


def test_boundary_intervals_are_not_zero_width_certainty():
    result = fit_models(sample_data().query("Status == 'Failed'"), NAMES)
    for fit in result.fits.values():
        rows = fit.results[fit.results.Parameter.isin(["DS", "ZI"])]
        boundary = rows[rows["Point Estimate"].isin([0.0, 1.0])]
        assert boundary[["Standard Error", "Lower CI", "Upper CI"]].isna().all().all()


def test_zero_time_app_status_reports_and_portable_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    by_label(app.text_area, "Failure times").set_value("0 0 10 20 30 40 50")
    by_label(app.text_area, "Censored times (optional)").set_value(
        "200 200 200 200 200 200 200 200 200 200"
    )
    by_label(app.button, "Use pasted data").click().run()
    by_label(app.multiselect, "Distributions to fit").set_value(NAMES[1:]).run()
    by_label(app.button, "Run analysis →").click().run()
    by_label(app.selectbox, "Model to explore").select("Weibull DSZI").run()
    by_label(app.number_input, "Estimate survival at (hours)").set_value(0).run()
    assert not app.exception and not app.error
    assert [m.value for m in app.metric] == ["88.2%", "0", "Not reached"]
    assert by_label(app.toggle, "Fitted curve CI").disabled
    for view in ["Weibull probability", "Density", "Q–Q", "P–P"]:
        by_label(app.selectbox, "Plot view").select(view).run()
        assert not app.exception
    by_label(app.selectbox, "Reference").select("Weibull DSZI").run()
    store = ProjectStore(app.session_state.project_path)
    run = store.get_run(app.session_state.project_doc["analyses"][0]["last_run_id"])
    assert sum(row["Time"] == 0 for row in run["data"]) == 2
    assert "Not reached" in run["result"]["fits"]["Weibull DSZI"]["quantiles"]["data"][1]
    html, pdf = build_report("DSZI", [run], include_data=True)
    assert b"Not reached" in html
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Not reached" in text and "88.24%" in text
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run["id"]) == run
    monkeypatch.setattr("analysis.fit_models", lambda *a, **k: pytest.fail("Unexpected refit"))
    reopened = analysis_app(timeout=90)
    assert not reopened.exception
    assert [m.value for m in reopened.metric] == ["88.2%", "0", "Not reached"]
    assert by_label(reopened.selectbox, "Reference").value == "Weibull DSZI"
