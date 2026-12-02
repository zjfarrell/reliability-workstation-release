import io
import json
from copy import deepcopy

import numpy as np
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
    DUAL_MODELS,
    DUAL_SETTINGS,
    DUAL_VIEW,
    DUAL_VIEWS,
    dual_example,
    fit_alt,
    outside_test_region,
    prediction_table,
    stress_summary,
    validate_alt_data,
)
from alt_plots import alt_chart
from projects import (
    ProjectStore,
    change_alt_mode,
    import_project_archive,
    new_analysis,
    new_project,
    project_root,
)
from reports import build_report, static_chart
from snapshots import pack, unpack


@pytest.fixture(scope="module")
def fitted():
    return fit_alt(dual_example(), DUAL_MODELS, stress_unit2="Other (positive)")


def reference(model, s1, s2):
    p = model.parameters
    if model.relationship == "Dual Exponential":
        life = p["c"] * np.exp(p["a"] / s1 + p["b"] / s2)
    elif model.relationship == "Power Exponential":
        life = p["c"] * np.exp(p["a"] / s1) * s2 ** p["n"]
    else:
        life = p["c"] * s1 ** p["m"] * s2 ** p["n"]
    return {
        "Weibull": lambda: weibull_min(p["beta"], scale=life),
        "Lognormal": lambda: lognorm(p["sigma"], scale=life),
        "Normal": lambda: norm(loc=life, scale=p["sigma"]),
        "Exponential": lambda: expon(scale=life),
    }[model.family]()


def test_twelve_dual_models_independent_likelihood_predictions_and_diagnostics(fitted):
    assert set(fitted.fits) == set(DUAL_MODELS)
    assert not fitted.notices
    data = dual_example()
    failures = data.Status == "Failed"
    scores = fitted.comparison.set_index("Model")
    for name, model in fitted.fits.items():
        ref = reference(model, data.Stress + 273.15, data.Stress2)
        ll = ref.logpdf(data.Time)[failures].sum() + ref.logsf(data.Time)[~failures].sum()
        assert scores.loc[name, "Log likelihood"] == pytest.approx(ll, rel=1e-9)
        assert scores.loc[name, "BIC"] == pytest.approx(
            -2 * ll + len(model.parameters) * np.log(len(data))
        )
        assert model.covariance is not None
        pred = prediction_table(model, [298.15, 50.0], 0.95, [0.01, 0.1, 0.5, 0.9])
        np.testing.assert_allclose(
            pred["Point Estimate"],
            reference(model, 298.15, 50.0).ppf([0.01, 0.1, 0.5, 0.9]),
            rtol=1e-9,
        )
        assert (pred["Lower Estimate"] <= pred["Point Estimate"]).all()
        assert (pred["Upper Estimate"] >= pred["Point Estimate"]).all()
        assert set(
            map(tuple, model.diagnostics[["stress", "stress 2"]].round(6).to_numpy())
        ) == set(map(tuple, data[["Stress", "Stress2"]].drop_duplicates().to_numpy()))
        for _, row in model.diagnostics.iterrows():
            dist = model.distribution([row["stress"] + 273.15, row["stress 2"]], 0.95)
            attr = {"Weibull": "alpha", "Exponential": "mean", "Normal": "mu", "Lognormal": "mu"}[
                model.family
            ]
            column = {
                "Weibull": "new alpha",
                "Exponential": "new 1/Lambda",
                "Normal": "new mu",
                "Lognormal": "new mu",
            }[model.family]
            assert row[column] == pytest.approx(getattr(dist, attr), rel=1e-7)


def test_dual_covariance_gradient_against_finite_difference(fitted):
    for model in fitted.fits.values():
        p = list(model.parameters.values())
        _, gradient = model.loglife([323.15, 70.0])
        numerical = []
        for i, key in enumerate(model.parameters):
            step = max(abs(p[i]), 1e-12) * 1e-5
            plus, minus = deepcopy(model), deepcopy(model)
            plus.parameters[key] += step
            minus.parameters[key] -= step
            numerical.append(
                (plus.loglife([323.15, 70.0])[0] - minus.loglife([323.15, 70.0])[0]) / (2 * step)
            )
        np.testing.assert_allclose(gradient, numerical, atol=1e-8, rtol=1e-6)


def test_dual_units_and_counts_preserve_predictions(fitted):
    data = dual_example()
    data.Stress = data.Stress * 9 / 5 + 32
    # Represent stress 2 as a temperature for a conversion round-trip test.
    data.Stress2 = data.Stress2 - 273.15
    data.Time /= 1000
    new = fit_alt(
        data,
        ["Weibull / Power Exponential", "Normal / Dual Power", "Lognormal / Dual Exponential"],
        stress_unit="°F",
        stress_unit2="°C",
    )
    for name, m in new.fits.items():
        converted = prediction_table(m, [298.15, 50.0], 0.95, [0.1, 0.5, 0.9])
        original = prediction_table(fitted.fits[name], [298.15, 50.0], 0.95, [0.1, 0.5, 0.9])
        np.testing.assert_allclose(
            converted["Point Estimate"] * 1000, original["Point Estimate"], rtol=1e-5
        )
        # Re-optimization after unit-conversion roundoff changes the Hessian:
        # Linux exhibited 0.043% endpoint drift despite point agreement at 1e-5.
        # Bound this solver sensitivity at 0.1%; the fixed-fit change of units
        # and covariance propagation are checked separately at 1e-10 below.
        np.testing.assert_allclose(
            converted.iloc[:, 1:] * 1000, original.iloc[:, 1:], rtol=1e-3, err_msg=name
        )
    data = dual_example()
    data.Count = 2
    counted = fit_alt(data, ["Weibull / Power Exponential"], stress_unit2="Other (positive)")
    expanded = data.loc[data.index.repeat(2)].copy()
    expanded.Count = 1
    repeated = fit_alt(expanded, ["Weibull / Power Exponential"], stress_unit2="Other (positive)")
    np.testing.assert_allclose(counted.comparison.iloc[:, 1:], repeated.comparison.iloc[:, 1:])
    summary = stress_summary(
        next(iter(counted.fits.values())), data, "°C", [298.15, 50.0], 0.95, "Other (positive)"
    )
    assert (summary.Failures + summary.Censored).sum() == 192


def test_dual_time_unit_covariance_transformation_preserves_intervals(fitted):
    # For a linear parameter change p_new = J p_old, covariance_new = J C J.T.
    # Dual-model c and Normal sigma carry time units; other coefficients do not.
    # No refit is involved, so this checks the mathematical unit-conversion
    # contract independently of optimizer stopping tolerances.
    factor = 0.001
    for name, model in fitted.fits.items():
        assert isinstance(model.covariance, np.ndarray)
        scales = np.array(
            [
                factor if key == "c" or (key == "sigma" and model.family == "Normal") else 1.0
                for key in model.parameters
            ]
        )
        transformed = deepcopy(model)
        transformed.parameters = {
            key: value * scale
            for (key, value), scale in zip(model.parameters.items(), scales, strict=True)
        }
        transformed.covariance = scales[:, None] * model.covariance * scales[None, :]
        original = prediction_table(model, [298.15, 50.0], 0.95, [0.1, 0.5, 0.9])
        converted = prediction_table(transformed, [298.15, 50.0], 0.95, [0.1, 0.5, 0.9])
        np.testing.assert_allclose(
            converted.iloc[:, 1:] / factor, original.iloc[:, 1:], rtol=1e-10, err_msg=name
        )


@pytest.mark.parametrize("bad", ["missing", "nan", "zero", "constant", "censor_only"])
def test_dual_validation_rejects_bad_second_stress_without_dropping_rows(bad):
    data = dual_example()
    if bad == "missing":
        data = data.drop(columns="Stress2")
    if bad == "nan":
        data.loc[0, "Stress2"] = np.nan
    if bad == "zero":
        data.loc[0, "Stress2"] = 0
    if bad == "constant":
        data.Stress2 = 60.0
    if bad == "censor_only":
        data.loc[(data.Stress == 70) & (data.Stress2 == 60), "Status"] = "Censored"
    with pytest.raises(ValueError):
        validate_alt_data(data, "°C", "Other (positive)")


def test_confounded_stress_effects_are_excluded():
    data = dual_example()
    data.Stress2 = 2 * (data.Stress + 273.15)
    with pytest.raises(ValueError, match="cannot be separated"):
        fit_alt(
            data,
            ["Weibull / Dual Exponential", "Weibull / Dual Power"],
            stress_unit2="Other (positive)",
        )


def test_heatmap_coordinates_bounds_and_snapshot_roundtrip(fitted):
    data = dual_example()
    result = unpack(json.loads(json.dumps(pack(fitted), sort_keys=True)))
    assert result.stress_unit2 == "Other (positive)"
    view = deepcopy(DUAL_VIEW)
    model = result.fits[view["selected"]]
    for plot in DUAL_VIEWS:
        view.update(plot_view=plot, show_km=True, show_km_ci=True)
        chart = alt_chart(result, model.name, data, DUAL_SETTINGS, view)
        assert chart.to_json()
        assert static_chart(chart).startswith(b"\x89PNG")
        if plot == "Life heatmap":
            heat = chart.data[0]
            i, j = 12, 34
            dist = model.distribution([heat.x[j] + 273.15, heat.y[i]], 0.95)
            assert 10 ** heat.z[i][j] == pytest.approx(dist.quantile(0.5))
            assert np.asarray(heat.customdata).shape == (60, 60, 3)
        else:
            points = [t for t in chart.data if t.customdata is not None]
            assert sum(len(t.x) for t in points) == int(
                data.loc[data.Status == "Failed", "Count"].sum()
            )
    assert outside_test_region(data, DUAL_VIEW)
    assert not outside_test_region(data, {**DUAL_VIEW, "use_stress": 85.0, "use_stress2": 70.0})
    triangle = data[~((data.Stress == 110) & (data.Stress2 == 85))]
    assert outside_test_region(triangle, {**DUAL_VIEW, "use_stress": 108.0, "use_stress2": 83.0})


def test_dual_workspace_model_change_saved_reports_reopen_and_archive(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "alt")
    by_label(app.selectbox, "Number of stresses").set_value(2).run()
    by_label(app.button, "Load dual-stress example").click().run()
    by_label(app.button, "Run ALT analysis →").click().run()
    assert not app.exception and not app.error and len(app.metric) == 4
    by_label(app.text_input, "Failure percentiles (%)").set_value("1, 5, 10, 50").run()
    by_label(app.number_input, "Use stress 1 (°C)").set_value(40).run()
    by_label(app.number_input, "Use stress 2 (%RH)").set_value(45).run()
    previous = [
        w
        for w in app._tree.get_widget_states().widgets
        if any(
            w.id.endswith("-" + k)
            for k in ["p_life_percentiles", "p_use_stress", "p_use_stress2", "p_mission"]
        )
    ]
    by_label(app.multiselect, "ALT models").set_value(["Weibull / Dual Power"]).run()
    by_label(app.button, "Run ALT analysis →").click()
    payload = app._tree.get_widget_states()
    payload.widgets.extend(previous)
    app._run(payload)
    assert not app.exception and not app.error
    assert by_label(app.number_input, "Use stress 2 (%RH)").proto.set_value
    assert by_label(app.text_input, "Failure percentiles (%)").value == "1, 5, 10, 50"
    monkeypatch.setattr(
        "alt.fit_alt",
        lambda *a, **k: pytest.fail("Reopening or prediction changes must not refit"),
    )
    for plot in DUAL_VIEWS:
        by_label(app.selectbox, "Plot view").select(plot).run()
        assert not app.exception and not app.error
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert run["workspace"] == "alt_dual" and run["view"]["use_stress2"] == 45
    heat = deepcopy(run)
    heat["view"]["plot_view"] = "Life heatmap"
    html, pdf = build_report(
        "Dual ALT", [store.get_run(doc["analyses"][0]["last_run_id"]), heat, run]
    )
    assert b"Use stress 2" in html
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "dual stress" in text and "Life heatmap" in text
    restored = ProjectStore(import_project_archive(store.export()))
    assert restored.get_run(run["id"]) == run
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and len(reopened.metric) == 4
    assert by_label(reopened.number_input, "Use stress 2 (%RH)").value == 45
    navigate(reopened, "life")
    assert len(reopened.metric) == 3 and not reopened.exception
    navigate(reopened, "alt")
    assert len(reopened.metric) == 4 and not reopened.exception


def test_dual_pasted_counts_and_invalid_second_stress_draft():
    app = analysis_app(timeout=90)
    navigate(app, "alt")
    by_label(app.selectbox, "Number of stresses").set_value(2).run()
    by_label(app.button, "Load dual-stress example").click().run()
    by_label(app.button, "Run ALT analysis →").click().run()
    rows = "Time,Status,Stress,Stress2,Count\n10,Failed,70,60,2\n20,Failed,70,60,1\n30,Censored,70,60,2\n8,Failed,90,60,1\n12,Failed,90,60,1\n4,Failed,90,85,1\n6,Failed,90,85,1"
    by_label(app.text_area, "ALT table").set_value(rows)
    by_label(app.button, "Use pasted ALT data").click().run()
    assert not app.exception and not app.error
    assert app.session_state.data.Stress2.tolist() == [60, 60, 60, 60, 60, 85, 85]
    assert app.session_state.data.Count.sum() == 9
    by_label(app.button, "Run ALT analysis →").click().run()
    assert not app.exception and not app.error and len(app.metric) == 4
    revision = app.session_state.revision
    app.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"Stress2": 0.0}},
        "added_rows": [],
        "deleted_rows": [],
    }
    app.run()
    assert app.error and not app.metric
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    active = next(a for a in doc["analyses"] if a["id"] == doc["active_analysis"])
    data = next(d for d in doc["datasets"] if d["id"] == active["dataset_id"])
    assert data["rows"][0]["Stress2"] == 0


def test_stress_count_preserves_separate_drafts_and_shared_dataset():
    doc = new_project("ALT", dual_example(), "alt_dual")
    analysis = doc["analyses"][0]
    sibling = new_analysis(analysis["dataset_id"], "Another dual analysis", "alt_dual")
    doc["analyses"].append(sibling)
    analysis["view"]["life_percentiles"] = "1, 5, 50"
    analysis["last_run_id"] = "saved-dual-run"
    original = deepcopy(analysis)
    original_data = deepcopy(doc["datasets"][0])
    change_alt_mode(doc, analysis, "alt")
    assert analysis["dataset_id"] != sibling["dataset_id"]
    assert analysis["view"]["life_percentiles"] == "1, 5, 50"
    assert analysis["last_run_id"] is None
    single = next(d for d in doc["datasets"] if d["id"] == analysis["dataset_id"])
    assert all("Stress2" not in row for row in single["rows"])
    single["rows"][0]["Time"] = 1234
    analysis["view"]["use_stress"] = 42
    analysis["last_run_id"] = "saved-single-run"
    change_alt_mode(doc, analysis, "alt_dual")
    for key in ("dataset_id", "settings", "view", "last_run_id"):
        assert analysis[key] == original[key]
    assert doc["datasets"][0] == original_data
    change_alt_mode(doc, analysis, "alt")
    assert analysis["view"]["use_stress"] == 42
    assert analysis["last_run_id"] == "saved-single-run"
    assert single["rows"][0]["Time"] == 1234
    assert len(doc["datasets"]) == 2


def test_existing_dual_and_single_analyses_share_alt_workspace(monkeypatch):
    doc = new_project("Existing dual project", dual_example(), "alt_dual")
    dual_id = doc["active_analysis"]
    doc["analyses"].append(new_analysis(doc["datasets"][0]["id"], "Single-stress analysis", "alt"))
    ProjectStore(project_root() / doc["id"]).save(doc, 0)
    app = analysis_app(timeout=90)
    assert not app.exception and not app.error
    assert by_label(app.selectbox, "Workspace").options == ["Accelerated life testing"]
    assert by_label(app.selectbox, "Number of stresses").value == 2
    assert len(by_label(app.selectbox, "Analysis").options) == 2
    by_label(app.button, "Run ALT analysis →").click().run()
    assert not app.error and not app.exception and len(app.metric) == 4
    metrics = [m.value for m in app.metric]
    dual_run = app.session_state.project_doc["analyses"][0]["last_run_id"]
    by_label(app.selectbox, "Analysis").set_value(doc["analyses"][1]["id"]).run()
    assert by_label(app.selectbox, "Number of stresses").value == 1
    by_label(app.selectbox, "Analysis").set_value(dual_id).run()
    assert by_label(app.selectbox, "Number of stresses").value == 2
    assert [m.value for m in app.metric] == metrics
    by_label(app.selectbox, "Number of stresses").set_value(1).run()
    assert not app.exception and not app.error
    assert not app.metric
    by_label(app.button, "Run ALT analysis →").click().run()
    assert not app.exception and not app.error and len(app.metric) == 4
    monkeypatch.setattr(
        "alt.fit_alt", lambda *a, **k: pytest.fail("Saved modes must reopen without fitting")
    )
    by_label(app.selectbox, "Number of stresses").set_value(2).run()
    assert not app.exception and not app.error
    assert [m.value for m in app.metric] == metrics
    assert app.session_state.project_doc["analyses"][0]["last_run_id"] == dual_run
    # Restore a completed dual run while the same analysis is in single mode.
    by_label(app.selectbox, "Number of stresses").set_value(1).run()
    project_page(app, "Reports")
    by_label(app.selectbox, "Completed run").set_value(dual_run).run()
    by_label(app.button, "Restore run inputs").click().run()
    assert not app.exception and not app.error
    assert by_label(app.selectbox, "Number of stresses").value == 2
    assert [m.value for m in app.metric] == metrics
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert by_label(reopened.selectbox, "Number of stresses").value == 2
    assert [m.value for m in reopened.metric] == metrics
