import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from autograd import grad
from pypdf import PdfReader
from scipy.stats import weibull_min
from test_app import analysis_app, by_label, navigate

from mechanism_models import SETTINGS, VIEW, calculate, chart
from projects import ProjectStore, import_project_archive, now
from reports import build_report
from snapshots import pack, unpack
from thermal_fitting import (
    active_fit,
    design_vector,
    example,
    fit,
    interval,
    key,
    log_prediction,
    objective,
)

MODELS = ["Thermal Coffin–Manson", "Norris–Landzberg"]


def settings(model=MODELS[0], compare=False):
    s = deepcopy(SETTINGS)
    s.update(mechanism=model, compare_enabled=compare)
    for prefix in ["a", "b"] if compare else ["a"]:
        rows = example(model, prefix)
        s["thermal_fits"][key(s, prefix)] = {
            "source": "Fit from data",
            "rows": rows,
            "fit": fit(rows, model),
        }
    return s


@pytest.mark.parametrize("model", MODELS)
def test_likelihood_matches_scipy_with_censoring_and_stationary_fit(model):
    rows = example(model)
    f = fit(rows, model)
    d = pd.DataFrame(f["rows"])
    z = design_vector(f, d.Minimum, d.Maximum, d.Frequency)
    eta = np.exp(log_prediction(f, z)[0])
    event = (d.Status == "Failed").to_numpy()
    ll = np.sum(
        d.Count.to_numpy()
        * np.where(
            event,
            weibull_min.logpdf(d.Cycles, f["beta"], scale=eta),
            weibull_min.logsf(d.Cycles, f["beta"], scale=eta),
        )
    )
    assert f["loglik"] == pytest.approx(ll, rel=1e-10)
    g = grad(
        lambda t: objective(
            t, z, np.log(d.Cycles.to_numpy()), event.astype(float), d.Count.to_numpy()
        )
    )(np.array(f["theta"]))
    assert np.max(np.abs(g)) / d.Count.sum() < 1e-5
    assert np.linalg.eigvalsh(f["covariance"]).min() > 0
    assert all(p["Lower CI"] < p["Estimate"] < p["Upper CI"] for p in f["parameters"])


def test_count_weighting_matches_expanded_and_censor_only_conditions():
    rows = example(MODELS[0])
    counts = deepcopy(rows)
    for r in counts:
        r["Count"] = 2
    expanded = rows + deepcopy(rows)
    a, b = fit(counts, MODELS[0]), fit(expanded, MODELS[0])
    assert a["coefficients"]["n"] == pytest.approx(b["coefficients"]["n"], rel=1e-5)
    assert a["loglik"] == pytest.approx(b["loglik"], rel=1e-9)
    rows.append(
        {
            "Cycles": 100.0,
            "Status": "Censored",
            "Minimum": 293.15,
            "Maximum": 383.15,
            "Frequency": 1.0,
            "Count": 2,
        }
    )
    assert fit(rows, MODELS[0])["runouts"] >= 2


def test_parameter_recovery_on_large_deterministic_quantile_sample():
    rows = []
    for lo, hi in [(20, 70), (-20, 80), (0, 125)]:
        for frequency in [0.5, 2.0]:
            eta = (
                1200
                * ((hi - lo) / 100) ** -1.9
                * frequency**0.33
                * np.exp(1414 * (1 / (hi + 273.15) - 1 / 373.15))
            )
            for q in (np.arange(300) + 0.5) / 300:
                t = eta * (-np.log1p(-q)) ** (1 / 2.5)
                stop = eta * 1.1
                rows.append(
                    {
                        "Cycles": min(t, stop),
                        "Status": "Failed" if t <= stop else "Censored",
                        "Minimum": lo + 273.15,
                        "Maximum": hi + 273.15,
                        "Frequency": frequency,
                        "Count": 1,
                    }
                )
    f = fit(rows, MODELS[1])
    assert f["coefficients"]["n"] == pytest.approx(1.9, abs=0.02)
    assert f["coefficients"]["m"] == pytest.approx(0.33, abs=0.01)
    assert f["coefficients"]["ea"] == pytest.approx(1414 * 8.617333262145e-5, abs=0.002)
    assert f["beta"] == pytest.approx(2.5, abs=0.03)


@pytest.mark.parametrize("model", MODELS)
def test_prediction_af_covariance_missions_units_and_diagnostics(model):
    s = settings(model, True)
    r = calculate(s)
    for d in r.designs:
        p = d["conditions"]
        f = d["fit"]
        pred = d["predictions"]
        assert d["projected"] == pytest.approx(pred[0]["Cycles"])
        assert d["reference"] == pytest.approx(pred[3]["Cycles"])
        assert d["af"] == pytest.approx(pred[0]["Cycles"] / pred[3]["Cycles"])
        assert all(v["Lower CI"] < v["Cycles"] < v["Upper CI"] for v in pred)
        zu = design_vector(f, p["use_min_k"], p["use_max_k"], p["use_frequency"])
        g = np.column_stack([zu - zu, np.zeros(1)])
        lo, hi = interval(f, np.array([0.0]), g)
        assert lo[0] == hi[0] == 1.0
    fig = chart(r)
    assert any(t.fill == "tonexty" for t in fig.data)
    assert not any(t.fill == "tonexty" for t in chart(r, thermal_fit_ci=False).data)
    assert len(chart(r, thermal_fit_diagnostics=True).data) == 5
    assert len(chart(r, thermal_fit_diagnostics=True, thermal_fit_points=False).data) == 1
    for prefix in ["a", "b"]:
        for side in ["use", "test"]:
            for end in ["min", "max"]:
                k = prefix + "_thermal_" + side + "_" + end
                s[k] = s[k] * 1.8 + 32
    s["thermal_temp_unit"] = "°F"
    converted = calculate(s)
    assert converted.designs[0]["af"] == pytest.approx(r.designs[0]["af"])
    s["mission_enabled"] = True
    mission = calculate(s).mission
    assert all("total_damage" in d for d in mission["designs"])
    assert r.designs[0]["af"] != r.designs[1]["af"]


def test_stale_inputs_confidence_switch_to_specified_and_model_isolation():
    s = settings()
    s["thermal_fit_confidence"] = 90.0
    with pytest.raises(ValueError, match="changed"):
        calculate(s)
    s["thermal_fit_confidence"] = 95.0
    b = s["thermal_fits"][key(s, "a")]
    b["rows"][0]["Cycles"] += 1
    with pytest.raises(ValueError, match="changed"):
        calculate(s)
    b["source"] = "Specified coefficients"
    assert calculate(s).designs[0].get("fit") is None
    s["mechanism"] = MODELS[1]
    assert active_fit(s, "a") is None
    mixed = settings(compare=True)
    mixed["thermal_fits"][key(mixed, "b")]["source"] = "Specified coefficients"
    assert chart(
        calculate(mixed), selected="Design B", show_comparison=False, thermal_fit_diagnostics=True
    ).data


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda r: [{**v, "Frequency": 1.0} for v in r], "Vary"),
        (lambda r: [{**v, "Status": "Censored"} for v in r], "failure"),
        (lambda r: [{**v, "Maximum": v["Minimum"]} for v in r], "exceed"),
        (lambda r: [{**v, "Count": 0.5} for v in r], "Count"),
        (lambda r: [{**v, "Cycles": 0.0} for v in r], "Cycles"),
        (lambda r: [{**v, "Status": "unknown"} for v in r], "outcome"),
    ],
)
def test_validation(mutation, match):
    with pytest.raises(ValueError, match=match):
        fit(mutation(example(MODELS[1])), MODELS[1])


def test_snapshot_and_report_without_refitting(monkeypatch):
    s = settings()
    r = calculate(s)
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    assert unpack(payload).designs == r.designs
    monkeypatch.setattr("thermal_fitting.fit", lambda *a: pytest.fail("Never refit a report"))
    run = {
        "id": "thermal-fit-test",
        "created_at": now(),
        "analysis_name": "Fitted thermal model",
        "dataset_name": "Thermal observations",
        "settings": s,
        "view": {**VIEW, "thermal_fit_diagnostics": True},
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    _html, pdf = build_report("Thermal fit", [run])
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for word in [
        "Weibull MLE",
        "fitted coefficients",
        "life predictions",
        "thermal observations",
        "Lower CI",
    ]:
        assert word in text


def test_ui_data_fit_confidence_stale_switches_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    by_label(app.selectbox, "Analysis type").set_value("physics_mechanism").run()
    by_label(app.selectbox, "Mechanism model").set_value(MODELS[1]).run()
    by_label(app.selectbox, "Coefficient source").set_value("Fit from data").run()
    assert app.error and not app.metric and not app.exception
    by_label(app.button, "Load synthetic thermal example").click().run()
    by_label(app.button, "Fit thermal model").click().run()
    assert not app.error and not app.exception and app.session_state.result.designs[0]["fit"]
    by_label(app.checkbox, "Observed vs predicted plot").check().run()
    by_label(app.number_input, "Fit confidence (%)").set_value(90.0).run()
    assert app.error and not app.metric
    by_label(app.button, "Fit thermal model").click().run()
    by_label(app.selectbox, "Thermal temperature unit").set_value("°F").run()
    assert not app.error and not app.exception
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    by_label(app.selectbox, "Coefficient source").set_value("Fit from data").run()
    by_label(app.button, "Load synthetic thermal example").click().run()
    by_label(app.button, "Fit thermal model").click().run()
    assert not app.error and not app.exception
    by_label(app.button, "Apply a mission profile").click().run()
    assert not app.exception and not app.error
    assert app.session_state.result.metric == "Reliability"
    assert "Lower CI" in app.session_state.result.timeline
    by_label(app.button, "Open source analysis").click().run()
    assert app.session_state.result.mission is None
    by_label(app.selectbox, "Displayed design").set_value("Design A").run()
    by_label(app.selectbox, "Coefficient source").set_value("Specified coefficients").run()
    by_label(app.selectbox, "Coefficient source").set_value("Fit from data").run()
    assert not app.error and not app.exception
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    run_id = doc["analyses"][-1]["last_run_id"]
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == store.get_run(run_id)
    monkeypatch.setattr("thermal_fitting.fit", lambda *a: pytest.fail("Reopening uses snapshot"))
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and reopened.metric
