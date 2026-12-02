import io
from copy import deepcopy

import numpy as np
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label

from analysis import fit_models, sample_data
from life_plots import CI_VIEWS, CURVE_VIEWS, PLOT_VIEWS, life_chart
from models import DEFAULT_MODELS as MODELS
from projects import ProjectStore
from reports import build_report


@pytest.fixture(scope="module")
def result():
    return fit_models(sample_data(), list(MODELS))


@pytest.mark.parametrize("view", CURVE_VIEWS)
def test_weibull_curves_match_closed_form_and_observations_are_preserved(result, view):
    data = sample_data()
    fit = result.fits["Weibull"]
    chart = life_chart(result, "Weibull", data, 1000, "hours", plot_view=view)
    traces = {t.name: t for t in chart.data}
    x = np.asarray(traces["Weibull"].x)
    h = (x / fit.alpha) ** fit.beta
    expected = {
        "Survival": lambda: np.exp(-h),
        "Failure probability": lambda: -np.expm1(-h),
        "Weibull probability": lambda: np.log(h),
        "Cumulative hazard": lambda: h,
        "Density": lambda: fit.beta / fit.alpha * (x / fit.alpha) ** (fit.beta - 1) * np.exp(-h),
        "Hazard": lambda: fit.beta / fit.alpha * (x / fit.alpha) ** (fit.beta - 1),
    }[view]()
    np.testing.assert_allclose(traces["Weibull"].y, expected, atol=1e-14)
    np.testing.assert_array_equal(
        sorted(traces["Failures"].x), sorted(data.query("Status == 'Failed'").Time)
    )
    np.testing.assert_array_equal(
        sorted(traces["Censored"].x), sorted(data.query("Status == 'Censored'").Time)
    )
    if view == "Weibull probability":
        slope = np.polyfit(np.log(x), traces["Weibull"].y, 1)
        assert slope[0] == pytest.approx(fit.beta)
        assert slope[1] == pytest.approx(-fit.beta * np.log(fit.alpha))
        assert chart.layout.xaxis.type == "log"


@pytest.mark.parametrize("model", list(MODELS))
def test_transformed_bands_are_ordered_and_enclose_fits(result, model):
    for view in ["Failure probability", "Weibull probability", "Cumulative hazard"]:
        chart = life_chart(
            result,
            model,
            sample_data(),
            1000,
            "hours",
            plot_view=view,
            show_km=True,
            show_km_ci=True,
        )
        band = [t for t in chart.data if t.legendgroup == "fit_ci"]
        lo, hi = np.asarray(band[1].y), np.asarray(band[0].y)
        curve = np.asarray(next(t for t in chart.data if t.name == model).y)
        valid = np.isfinite(lo) & np.isfinite(hi) & np.isfinite(curve)
        assert valid.sum() > 100
        assert np.all(lo[valid] <= curve[valid] + 1e-12)
        assert np.all(hi[valid] >= curve[valid] - 1e-12)
        assert sum("Kaplan" in (t.name or "") for t in chart.data) == 2
        assert not any(np.isinf(np.asarray(t.y)).any() for t in chart.data)


def test_hazard_and_density_do_not_invent_point_estimates_or_bands(result):
    for view in ["Hazard", "Density"]:
        chart = life_chart(
            result,
            "Weibull",
            sample_data(),
            1000,
            "hours",
            plot_view=view,
            show_all=True,
            show_km=True,
            show_km_ci=True,
            show_fitted_ci=True,
        )
        assert not any("CI" in (t.name or "") or "Kaplan" in (t.name or "") for t in chart.data)
        assert set(MODELS).issubset({t.name for t in chart.data})
        failures = next(t for t in chart.data if t.name == "Failures")
        assert failures.marker.symbol == "line-ns"
        assert np.all(np.asarray(failures.y) < 0)


def test_zero_target_and_saturated_tails_are_valid_plotly_figures(result):
    for view in PLOT_VIEWS:
        for mission in [0, 1e12]:
            chart = life_chart(
                result,
                "Lognormal",
                sample_data(),
                mission,
                "hours",
                plot_view=view,
                show_km=True,
                show_km_ci=True,
            )
            assert chart.to_json()
            assert all(not np.isinf(np.asarray(t.y)).any() for t in chart.data)
            if view == "Weibull probability" and mission == 0:
                assert not any(t.name == "Your target time" for t in chart.data)


def test_views_autosave_reopen_and_report_without_refitting(monkeypatch):
    app = analysis_app(timeout=45)
    fingerprint = app.session_state.analysis_key
    monkeypatch.setattr(
        "analysis.fit_models", lambda *a, **k: pytest.fail("Plot changes must not refit")
    )
    for view in PLOT_VIEWS:
        by_label(app.selectbox, "Plot view").select(view).run()
        assert not app.exception
        assert app.session_state.analysis_key == fingerprint
        assert by_label(app.toggle, "Fitted curve CI").disabled == (
            view not in CI_VIEWS and view != "Distribution probability"
        )
        store = ProjectStore(app.session_state.project_path)
        run_id = app.session_state.project_doc["analyses"][0]["last_run_id"]
        run = store.get_run(run_id)
        assert run["view"]["plot_view"] == view
        html, pdf = build_report("Lab", [run])
        assert f"{view} plot".encode() in html
        pages = PdfReader(io.BytesIO(pdf)).pages
        assert len(pages) >= 2
        assert all(page.extract_text().strip() for page in pages)
        assert b"engineering evidence" in html and b"software record" in html
        assert view in pages[0].extract_text()
    reopened = analysis_app(timeout=45)
    assert not reopened.exception
    assert by_label(reopened.selectbox, "Plot view").value == PLOT_VIEWS[-1]


def test_older_projects_and_snapshots_default_to_survival():
    app = analysis_app(timeout=45)
    store = ProjectStore(app.session_state.project_path)
    doc, version, _ = store.load()
    doc["analyses"][0]["view"].pop("plot_view")
    store.save(doc, version)
    legacy_run = deepcopy(store.runs()[0])
    legacy_run["view"].pop("plot_view")
    html, pdf = build_report("Old project", [legacy_run])
    assert b"Survival plot" in html
    assert pdf.startswith(b"%PDF")
    reopened = analysis_app(timeout=45)
    assert not reopened.exception
    assert by_label(reopened.selectbox, "Plot view").value == "Survival"
    assert reopened.metric[0].value == "66.0%"
