import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.stats import expon, lognorm, norm, weibull_min
from test_app import (
    analysis_app,
    by_label,
    navigate,
    project_page,
)

from alt import (
    ALT_MODELS,
    ALT_SETTINGS,
    ALT_VIEW,
    ALT_VIEWS,
    ALTModel,
    alt_example,
    expanded_alt,
    fit_alt,
    prediction_table,
    stress_summary,
    stress_values,
    validate_alt_data,
)
from alt_plots import alt_chart
from analysis import fitted_time_bounds
from projects import ProjectStore, import_project_archive
from reports import build_report
from snapshots import pack, unpack


@pytest.fixture(scope="module")
def result():
    return fit_alt(alt_example(), ALT_MODELS)


def independent_life(model, stress):
    p = model.parameters
    if model.relationship == "Exponential":
        return p["b"] * np.exp(p["a"] / stress)
    if model.relationship == "Eyring":
        return np.exp(p["a"] / stress - p["c"]) / stress
    return p["a"] * stress ** p["n"]


def scipy_distribution(model, stress):
    life = independent_life(model, stress)
    p = model.parameters
    return {
        "Weibull": lambda: weibull_min(p["beta"], scale=life),
        "Lognormal": lambda: lognorm(p["sigma"], scale=life),
        "Normal": lambda: norm(loc=life, scale=p["sigma"]),
        "Exponential": lambda: expon(scale=life),
    }[model.family]()


def test_all_twelve_fits_match_independent_censored_likelihood_and_predictions(result):
    assert set(result.fits) == set(ALT_MODELS)
    data = alt_example()
    f, c, sf, sc = expanded_alt(data, "°C")
    for name, model in result.fits.items():
        expected = (
            scipy_distribution(model, sf).logpdf(f).sum()
            + scipy_distribution(model, sc).logsf(c).sum()
        )
        scores = result.comparison.set_index("Model").loc[name]
        assert scores["Log likelihood"] == pytest.approx(expected, rel=1e-8)
        assert scores.BIC == pytest.approx(
            -2 * expected + len(model.parameters) * np.log(len(f) + len(c)), rel=1e-8
        )
        d = model.distribution(298.15, 0.95)
        reference = scipy_distribution(model, 298.15)
        np.testing.assert_allclose(
            d.quantile([0.1, 0.5, 0.9]), reference.ppf([0.1, 0.5, 0.9]), rtol=1e-8
        )
        assert d.mean == pytest.approx(reference.mean())
        assert model.covariance is not None
        table = prediction_table(model, 298.15, 0.95, [0.1, 0.5, 0.9])
        np.testing.assert_allclose(table["Point Estimate"], reference.ppf([0.1, 0.5, 0.9]))
        lo, hi = fitted_time_bounds(d, [0.1, 0.5, 0.9], 0.95)
        np.testing.assert_allclose(table["Lower Estimate"], lo, rtol=1e-7)
        np.testing.assert_allclose(table["Upper Estimate"], hi, rtol=1e-7)
        assert np.all(table["Lower Estimate"] <= table["Point Estimate"])
        assert np.all(table["Upper Estimate"] >= table["Point Estimate"])


@pytest.mark.parametrize("error_mode", ["warn", "raise"])
def test_power_optimizer_trial_warnings_do_not_mark_valid_fit_as_bad(error_mode):
    with np.errstate(all=error_mode):
        fitted = fit_alt(alt_example(), ["Weibull / Power"])
        assert np.geterr()["divide"] == error_mode
    assert not fitted.notices
    model = fitted.fits["Weibull / Power"]
    assert model.covariance is not None
    assert np.isfinite(prediction_table(model, 323.15, 0.95, [0.1, 0.5, 0.9])).all().all()


def test_nonfinite_final_likelihood_is_rejected(monkeypatch):
    from reliability import ALT_fitters

    original = ALT_fitters.Fit_Weibull_Power
    f, c, sf, sc = expanded_alt(alt_example(), "°C")
    time_scale, stress_scale = np.median(np.r_[f, c]), np.median(np.r_[sf, sc])
    with np.errstate(all="ignore"):
        good = original(
            failures=f / time_scale,
            right_censored=c / time_scale,
            failure_stress=sf / stress_scale,
            right_censored_stress=sc / stress_scale,
            optimizer="best",
            print_results=False,
            show_probability_plot=False,
            show_life_stress_plot=False,
        )

    class InvalidFinalLikelihood:
        def __new__(cls, **kwargs):
            return good

        @staticmethod
        def LL(*args):
            return np.nan

    monkeypatch.setattr(ALT_fitters, "Fit_Weibull_Power", InvalidFinalLikelihood)
    with pytest.raises(ValueError, match="final likelihood"):
        fit_alt(alt_example(), ["Weibull / Power"])


def test_unusable_covariance_still_has_actionable_notice(monkeypatch):
    monkeypatch.setattr(
        "alt.hessian", lambda objective: lambda params: np.zeros((len(params), len(params)))
    )
    fitted = fit_alt(alt_example(), ["Weibull / Power"])
    assert fitted.fits["Weibull / Power"].covariance is None
    assert any("confidence intervals unavailable" in notice for notice in fitted.notices)


def test_explicit_refit_saves_updated_fitting_messages(monkeypatch):
    def fit_with_old_notice(*args, **kwargs):
        result = fit_alt(*args, **kwargs)
        result.notices = ["Old optimizer warning"]
        return result

    monkeypatch.setattr("alt.fit_alt", fit_with_old_notice)
    app = analysis_app(timeout=90)
    navigate(app, "alt")
    old_id = app.session_state.project_doc["analyses"][-1]["last_run_id"]
    monkeypatch.setattr("alt.fit_alt", fit_alt)
    by_label(app.button, "Run ALT analysis →").click().run()
    assert not app.error and not app.exception
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    new_id = doc["analyses"][-1]["last_run_id"]
    assert new_id != old_id
    assert not store.get_run(new_id)["result"]["notices"]
    assert store.get_run(old_id)["result"]["notices"] == ["Old optimizer warning"]


def test_temperature_units_and_time_units_preserve_model_meaning(result):
    data = alt_example()
    for unit in ["K", "°F"]:
        other = data.copy()
        other.Stress = other.Stress + 273.15 if unit == "K" else other.Stress * 9 / 5 + 32
        fitted = fit_alt(other, ["Weibull / Exponential", "Lognormal / Power"], stress_unit=unit)
        for name, m in fitted.fits.items():
            original = result.fits[name]
            np.testing.assert_allclose(
                list(m.parameters.values()), list(original.parameters.values()), rtol=1e-5
            )
            np.testing.assert_allclose(
                prediction_table(m, 298.15, 0.95, [0.1, 0.5, 0.9]),
                prediction_table(original, 298.15, 0.95, [0.1, 0.5, 0.9]),
                rtol=1e-5,
            )
    data.Time /= 1000
    small = fit_alt(data, ["Weibull / Eyring", "Normal / Power"])
    for name, m in small.fits.items():
        columns = ["Lower Estimate", "Point Estimate", "Upper Estimate"]
        np.testing.assert_allclose(
            1000 * prediction_table(m, 298.15, 0.95, [0.1, 0.5, 0.9])[columns],
            prediction_table(result.fits[name], 298.15, 0.95, [0.1, 0.5, 0.9])[columns],
            rtol=1e-5,
        )


def test_counts_equal_repeated_observations_and_are_retained():
    data = alt_example()
    data.loc[0, "Count"] = 3
    counted = fit_alt(data, ["Weibull / Exponential"])
    expanded = data.loc[data.index.repeat(data.Count)].reset_index(drop=True)
    expanded.Count = 1
    repeated = fit_alt(expanded, ["Weibull / Exponential"])
    np.testing.assert_allclose(
        counted.comparison.select_dtypes("number"), repeated.comparison.select_dtypes("number")
    )
    model = counted.fits["Weibull / Exponential"]
    summary = stress_summary(model, data, "°C", 298.15, 0.95)
    assert summary.Failures.sum() + summary.Censored.sum() == 50
    expected = independent_life(model, 298.15) / independent_life(
        model, stress_values(summary.Stress, "°C")
    )
    np.testing.assert_allclose(summary["Acceleration factor"], expected)


@pytest.mark.parametrize(
    "change",
    [
        "bad_time",
        "zero",
        "stress_nan",
        "absolute_zero",
        "unknown_status",
        "bad_count",
        "one_stress",
        "censor_only",
        "no_spread",
    ],
)
def test_alt_rejects_invalid_or_unsupported_observations_without_dropping(change):
    data = alt_example()
    if change == "bad_time":
        data.loc[0, "Time"] = np.nan
    if change == "zero":
        data.loc[0, "Time"] = 0
    if change == "stress_nan":
        data.loc[0, "Stress"] = np.nan
    if change == "absolute_zero":
        data.loc[0, "Stress"] = -273.15
    if change == "unknown_status":
        data.loc[0, "Status"] = "unknown"
    if change == "bad_count":
        data.loc[0, "Count"] = 0
    if change == "one_stress":
        data.Stress = 90
    if change == "censor_only":
        data.loc[data.Stress == 110, "Status"] = "Censored"
    if change == "no_spread":
        data.Time = 100
    original = data.copy(deep=True)
    with pytest.raises(ValueError):
        validate_alt_data(data)
    pd.testing.assert_frame_equal(data, original)


def test_prediction_covariance_matches_independent_finite_difference():
    # Include off-diagonal terms: independent coefficient bounds are not a
    # substitute for propagation of the joint covariance.
    model = ALTModel(
        "Weibull / Exponential",
        {"a": 4200.0, "b": 0.015, "beta": 2.2},
        np.array([[40000.0, -0.7, 0.2], [-0.7, 0.000025, -0.000004], [0.2, -0.000004, 0.025]]),
        pd.DataFrame(),
        pd.DataFrame(),
        "known",
    )
    p = np.array(list(model.parameters.values()))
    q = 0.1

    def logq(v):
        return np.log(v[1]) + v[0] / 298.15 + np.log(-np.log1p(-q)) / v[2]

    steps = np.abs(p) * 1e-5
    grad = np.array(
        [
            (logq(p + np.eye(3)[i] * steps[i]) - logq(p - np.eye(3)[i] * steps[i])) / (2 * steps[i])
            for i in range(3)
        ]
    )
    width = norm.ppf(0.975) * np.sqrt(grad @ model.covariance @ grad)
    lo, point, hi = model.quantile_bounds(298.15, q, 0.95)
    np.testing.assert_allclose(
        [lo, point, hi], np.exp([logq(p) - width, logq(p), logq(p) + width]), rtol=1e-8
    )
    no_ci = deepcopy(model)
    no_ci.covariance = None
    assert prediction_table(no_ci, 298.15, 0.95, [0.1, 0.5]).loc[:, "Lower Estimate"].isna().all()


def test_snapshots_keep_covariance_parameter_order_and_all_plot_views(result):
    # Project JSON sorts keys; parameter order must remain explicit.
    restored = unpack(json.loads(json.dumps(pack(result), sort_keys=True, allow_nan=False)))
    for name in ALT_MODELS:
        np.testing.assert_allclose(
            prediction_table(restored.fits[name], 298.15, 0.95, [0.1, 0.5, 0.9]),
            prediction_table(result.fits[name], 298.15, 0.95, [0.1, 0.5, 0.9]),
        )
    data = alt_example()
    for view in ALT_VIEWS:
        for km in [False, True]:
            chart = alt_chart(
                restored,
                "Weibull / Exponential",
                data,
                ALT_SETTINGS,
                {**ALT_VIEW, "plot_view": view, "show_km": km, "show_km_ci": km},
            )
            assert chart.to_json()
            assert all(not np.isinf(np.asarray(t.y, dtype=float)).any() for t in chart.data)
            assert any("CI" in (t.name or "") for t in chart.data)
            if view == "Life vs stress":
                assert chart.layout.yaxis.type == "log"
            else:
                failures = [t for t in chart.data if t.customdata is not None]
                assert sum(len(t.x) for t in failures) == int(
                    data.loc[data.Status == "Failed", "Count"].sum()
                )


@pytest.mark.parametrize("custom", [False, True])
def test_model_changes_preserve_percentiles_and_prediction_controls(custom):
    app = analysis_app(timeout=90)
    navigate(app, "alt")
    if custom:
        by_label(app.text_input, "Failure percentiles (%)").set_value("1, 5, 10, 50").run()
        by_label(app.number_input, "Use stress (°C)").set_value(40).run()
    prediction_keys = ["p_life_percentiles", "p_use_stress", "p_mission", "p_show_fitted_ci"]
    previous = [
        w
        for w in app._tree.get_widget_states().widgets
        if any(w.id.endswith("-" + key) for key in prediction_keys)
    ]
    by_label(app.multiselect, "ALT models").set_value(["Weibull / Power"]).run()
    by_label(app.button, "Run ALT analysis →").click()
    payload = app._tree.get_widget_states()
    # The browser can still submit values from the controls that just unmounted.
    # AppTest normally omits these, hiding a browser-only remount/reset bug.
    payload.widgets.extend(previous)
    app._run(payload)
    assert not app.exception and not app.error
    assert by_label(app.text_input, "Failure percentiles (%)").proto.set_value
    assert by_label(app.number_input, "Use stress (°C)").proto.set_value
    assert by_label(app.text_input, "Failure percentiles (%)").value == (
        "1, 5, 10, 50" if custom else "10, 50, 90"
    )
    assert by_label(app.number_input, "Use stress (°C)").value == (40 if custom else 25)
    assert by_label(app.number_input, "Target time (hours)").value == 1000
    assert by_label(app.toggle, "Fitted curve CI").value is True
    by_label(app.button, "Run ALT analysis →").click().run()
    assert not app.exception and not app.error
    assert len(app.metric) == 4


def test_workspace_switch_autosave_prediction_changes_reports_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    life_key = app.session_state.analysis_key
    navigate(app, "alt")
    assert not app.exception and not app.error and len(app.metric) == 4
    alt_key = app.session_state.analysis_key
    monkeypatch.setattr(
        "alt.fit_alt", lambda *a, **k: pytest.fail("Prediction/view change must not refit")
    )
    by_label(app.number_input, "Use stress (°C)").set_value(40).run()
    assert not app.exception and app.session_state.analysis_key == alt_key
    by_label(app.text_input, "Failure percentiles (%)").set_value("1, 5, 10, 50").run()
    for view in ALT_VIEWS:
        by_label(app.selectbox, "Plot view").select(view).run()
        assert not app.exception and not app.error
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    assert len(doc["analyses"]) == 2 and doc["analyses"][-1]["workspace"] == "alt"
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert run["view"]["use_stress"] == 40
    assert run["result"]["workspace"] == "alt"
    html, pdf = build_report(
        "Mixed project", [store.get_run(doc["analyses"][0]["last_run_id"]), run], include_data=True
    )
    assert b"Accelerated life testing" in html and b"Kelvin" in html
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert (
        "40" in text and "Stress-level summary" in text and "Survival confidence interval" in text
    )
    imported = import_project_archive(store.export())
    assert ProjectStore(imported).get_run(run["id"]) == run
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and len(reopened.metric) == 4
    assert by_label(reopened.number_input, "Use stress (°C)").value == 40
    navigate(reopened, "life")
    assert not reopened.exception and len(reopened.metric) == 3
    assert reopened.session_state.analysis_key == life_key
    navigate(reopened, "alt")
    assert not reopened.exception and len(reopened.metric) == 4
    by_label(reopened.selectbox, "Stress unit").select("K").run()
    assert not reopened.metric
    project_page(reopened, "Reports")
    by_label(reopened.button, "Restore run inputs").click().run()
    assert not reopened.exception and len(reopened.metric) == 4
    # Restored inputs now have an isolated dataset with managed unit declarations.
    assert reopened.session_state.p_stress_unit == "°C"


def test_pasted_alt_data_validation_and_recoverable_incomplete_drafts():
    app = analysis_app(timeout=90)
    navigate(app, "alt")
    csv = "Time,Status,Stress,Count\n10,Failed,100,2\n20,Failed,100,1\n30,Failed,80,1\n40,Censored,80,2"
    by_label(app.text_area, "ALT table").set_value(csv)
    by_label(app.button, "Use pasted ALT data").click().run()
    assert not app.exception and not app.error and not app.metric
    by_label(app.button, "Run ALT analysis →").click().run()
    assert not app.exception and len(app.metric) == 4
    revision = app.session_state.revision
    app.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"Stress": None}},
        "added_rows": [],
        "deleted_rows": [],
    }
    app.run()
    assert app.error and not app.metric and not app.exception
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    data = next(d for d in doc["datasets"] if d["id"] == doc["analyses"][-1]["dataset_id"])
    assert data["rows"][0]["Stress"] is None
