import io

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.stats import norm
from test_app import analysis_app, by_label, project_page

from analysis import fit_models, fitted_time_bounds, sample_data
from estimates import parse_percentiles
from life_data import grouped_example
from life_plots import CI_VIEWS, life_chart
from models import STANDARD_MODELS
from projects import DEFAULT_SETTINGS, ProjectStore, fingerprint, frame_rows, import_project_archive
from reports import build_report, static_chart
from snapshots import pack, unpack


def test_percentile_input_is_explicit_sorted_and_deduplicated():
    assert parse_percentiles("B10, 5%; 1  50\n90 5") == [0.01, 0.05, 0.1, 0.5, 0.9]
    assert parse_percentiles(".1") == [0.001]  # Percent, not a guessed fraction.
    for text in [
        "",
        "0",
        "100",
        "-1",
        "NaN",
        "inf",
        "word",
        ",,",
        "1, 100",
        ",".join(str(i) for i in range(1, 22)),
    ]:
        with pytest.raises(ValueError):
            parse_percentiles(text)


@pytest.fixture(scope="module")
def all_standard():
    data = sample_data()
    data.Time /= 3000
    q = [0.01, 0.05, 0.1, 0.5, 0.95]
    return data, fit_models(data, STANDARD_MODELS, 0.925, quantiles=q), q


def test_all_standard_custom_quantiles_intervals_and_reopened_curves(all_standard):
    data, result, q = all_standard
    assert set(result.fits) == set(STANDARD_MODELS)
    restored = unpack(pack(result))
    for name, fit in result.fits.items():
        np.testing.assert_array_equal(fit.quantiles.Quantile, q)
        np.testing.assert_allclose(fit.quantiles["Point Estimate"], fit.distribution.quantile(q))
        lo, hi = fitted_time_bounds(fit.distribution, q, 0.925)
        np.testing.assert_allclose(lo, fit.quantiles["Lower Estimate"], equal_nan=True)
        np.testing.assert_allclose(hi, fit.quantiles["Upper Estimate"], equal_nan=True)
        np.testing.assert_allclose(
            fitted_time_bounds(restored.fits[name].distribution, q, 0.925), [lo, hi], equal_nan=True
        )
        if name == "Beta":
            assert np.isnan(lo).all() and np.isnan(hi).all()
            continue
        assert np.all(lo <= fit.quantiles["Point Estimate"])
        assert np.all(hi >= fit.quantiles["Point Estimate"])
        for view in CI_VIEWS:
            chart = life_chart(
                restored,
                name,
                data,
                0.5,
                "fraction",
                plot_view=view,
                ci_orientation="Time",
                show_km_ci=True,
            )
            band = [t for t in chart.data if t.legendgroup == "fit_ci"]
            assert len(band) == 2 and band[1].fill == "tonextx"
            assert "92.5% CI (time)" in band[1].name
            np.testing.assert_array_equal(band[0].y, band[1].y)
            lower, upper = np.asarray(band[1].x), np.asarray(band[0].x)
            valid = np.isfinite(lower) & np.isfinite(upper)
            assert valid.sum() > 10
            assert np.all(lower[valid] <= upper[valid])
            assert any(t.fill == "tonexty" and t.legendgroup == "km_ci" for t in chart.data)


def test_weibull_time_bounds_match_independent_delta_method_and_widen():
    fit = fit_models(grouped_example(), ["Weibull"], 0.985, quantiles=[0.01, 0.05, 0.5]).fits[
        "Weibull"
    ]
    q = np.array([0.01, 0.05, 0.5])
    log_h = np.log(-np.log1p(-q))
    v = np.log(fit.alpha) + log_h / fit.beta
    variance = (
        (fit.alpha_SE / fit.alpha) ** 2
        + (log_h * fit.beta_SE / fit.beta**2) ** 2
        - 2 * log_h * fit.Cov_alpha_beta / (fit.alpha * fit.beta**2)
    )
    z = norm.ppf((1 + 0.985) / 2)
    expected = [np.exp(v - z * np.sqrt(variance)), np.exp(v + z * np.sqrt(variance))]
    np.testing.assert_allclose(fitted_time_bounds(fit.distribution, q, 0.985), expected)
    np.testing.assert_allclose(
        fit.quantiles[["Lower Estimate", "Upper Estimate"]].to_numpy().T, expected
    )
    lower90, upper90 = fitted_time_bounds(fit.distribution, q, 0.9)
    assert np.all(expected[0] < lower90) and np.all(expected[1] > upper90)


def test_exponential_custom_quantiles_follow_time_unit_scaling():
    data = sample_data()
    original = fit_models(
        data, ["Exponential", "Exponential 2P"], 0.925, quantiles=[0.01, 0.05, 0.95]
    )
    data.Time /= 1000
    scaled = fit_models(
        data, ["Exponential", "Exponential 2P"], 0.925, quantiles=[0.01, 0.05, 0.95]
    )
    for name in original.fits:
        columns = ["Lower Estimate", "Point Estimate", "Upper Estimate"]
        np.testing.assert_allclose(
            original.fits[name].quantiles[columns],
            1000 * scaled.fits[name].quantiles[columns],
            rtol=1e-5,
        )


def test_adjusted_and_compound_custom_quantiles_preserve_unavailable_bounds():
    data = pd.DataFrame(
        {
            "Time": [0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 200.0],
            "Status": ["Failed"] * 6 + ["Censored"],
            "Count": [2, 1, 1, 1, 1, 1, 10],
        }
    )
    q = [0.01, 0.05, 0.2, 0.9]
    result = fit_models(data, ["Weibull ZI", "Weibull DSZI"], 0.925, quantiles=q)
    for fit in result.fits.values():
        assert fit.quantiles.Quantile.tolist() == q
        assert fit.quantiles.Status[:2].tolist() == ["At time zero"] * 2
        assert fit.quantiles["Lower Estimate"].isna().all()
    assert result.fits["Weibull DSZI"].quantiles.Status.iloc[-1] == "Not reached"
    positive = sample_data()
    compound = fit_models(
        positive, ["Weibull mixture", "Weibull competing risks", "Weibull DS"], 0.925, quantiles=q
    )
    assert len(compound.fits) == 3
    for name, fit in compound.fits.items():
        assert fit.quantiles.Quantile.tolist() == q
        assert fit.quantiles["Lower Estimate"].isna().all()
        chart = life_chart(compound, name, positive, 1000, "hours", ci_orientation="Time")
        assert not any(t.legendgroup == "fit_ci" for t in chart.data)


def test_time_chart_coordinates_are_quantile_bounds_and_printed_horizontally(monkeypatch):
    result = fit_models(sample_data(), ["Weibull"], 0.925)
    chart = life_chart(
        result,
        "Weibull",
        sample_data(),
        1000,
        "hours",
        ci_orientation="Time",
        plot_view="Weibull probability",
    )
    hi, lo = [t for t in chart.data if t.legendgroup == "fit_ci"]
    q = -np.expm1(-np.exp(np.asarray(lo.y)))
    assert q.min() < 0.001 and q.max() > 0.999  # Covers the visible probability window.
    expected = fitted_time_bounds(result.fits["Weibull"].distribution, q, 0.925)
    np.testing.assert_allclose(lo.x, expected[0], rtol=1e-8)
    np.testing.assert_allclose(hi.x, expected[1], rtol=1e-8)
    from matplotlib.axes import Axes

    original = Axes.fill_betweenx
    captured = []

    def capture(self, y, x1, x2, **kwargs):
        captured.append((y, x1, x2))
        return original(self, y, x1, x2, **kwargs)

    monkeypatch.setattr(Axes, "fill_betweenx", capture)
    assert static_chart(chart).startswith(b"\x89PNG")
    assert len(captured) == 1
    np.testing.assert_array_equal(captured[0], [lo.y, lo.x, hi.x])


def test_default_settings_preserve_old_saved_fingerprint():
    old = {
        "unit": "hours",
        "models": ["Weibull", "Lognormal", "Exponential", "Gamma"],
        "confidence": 95,
    }
    assert fingerprint(frame_rows(sample_data()), old) == fingerprint(
        frame_rows(sample_data()), DEFAULT_SETTINGS
    )
    assert fingerprint([], old) == fingerprint([], {**old, "confidence": 95.0})


def test_custom_estimates_autosave_reports_and_portable_reopen_without_refit(monkeypatch):
    app = analysis_app(timeout=60)
    by_label(app.selectbox, "Confidence level").select("Custom").run()
    by_label(app.number_input, "Custom confidence (%)").set_value(92.5).run()
    by_label(app.text_input, "Failure percentiles (%)").set_value("B1, 5, 10, 50, 95").run()
    assert not app.metric
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception and not app.error
    np.testing.assert_array_equal(
        app.session_state.result.fits["Weibull"].quantiles.Quantile, [0.01, 0.05, 0.1, 0.5, 0.95]
    )
    key = app.session_state.analysis_key
    monkeypatch.setattr("analysis.fit_models", lambda *a, **k: pytest.fail("Unexpected refit"))
    by_label(app.selectbox, "Confidence bounds on").select("Time").run()
    by_label(app.selectbox, "Plot view").select("Weibull probability").run()
    assert not app.exception and app.session_state.analysis_key == key
    store = ProjectStore(app.session_state.project_path)
    run = store.get_run(app.session_state.project_doc["analyses"][0]["last_run_id"])
    assert run["settings"]["confidence"] == 92.5 and run["view"]["ci_orientation"] == "Time"
    html, pdf = build_report("Custom estimates", [run])
    assert b"92.5%" in html and b"Fitted confidence bounds" in html
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "92.5%" in text and "0.01" in text and "Time" in text
    imported = import_project_archive(store.export())
    restored = ProjectStore(imported).get_run(run["id"])
    assert restored == run
    reopened = analysis_app(timeout=60)
    assert not reopened.exception and len(reopened.metric) == 3
    assert by_label(reopened.selectbox, "Confidence level").value == "Custom"
    assert by_label(reopened.number_input, "Custom confidence (%)").value == 92.5
    assert by_label(reopened.text_input, "Failure percentiles (%)").value == "B1, 5, 10, 50, 95"
    assert by_label(reopened.selectbox, "Confidence bounds on").value == "Time"
    by_label(reopened.selectbox, "Plot view").select("Density").run()
    assert not any(w.label == "Confidence bounds on" for w in reopened.selectbox)
    by_label(reopened.selectbox, "Plot view").select("Survival").run()
    assert by_label(reopened.selectbox, "Confidence bounds on").value == "Time"
    by_label(reopened.text_input, "Failure percentiles (%)").set_value("0, 100").run()
    assert reopened.error and not reopened.metric and not reopened.exception
    project_page(reopened, "Reports")
    by_label(reopened.button, "Restore run inputs").click().run()
    assert not reopened.exception and len(reopened.metric) == 3
