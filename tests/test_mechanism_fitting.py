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

from eyring_models import FORMS, VIEWS
from mechanism_fitting import (
    active_fit,
    bank,
    canonical_stress,
    context,
    design_vector,
    example,
    extrapolates,
    fit,
    frame,
    interval,
    key,
    log_prediction,
)
from mechanism_models import KB, SETTINGS, VIEW, calculate, chart, result_notes
from projects import ProjectStore, import_project_archive, now
from reports import build_report
from snapshots import pack, unpack
from stress_units import convert_stress
from thermal_fitting import objective

CASES = [
    ("Arrhenius", None, False),
    ("Hallberg–Peck", None, False),
    ("Black’s equation", None, False),
] + [
    ("Generalized Eyring", f, b)
    for f in FORMS
    for b in ([False] if f == FORMS[0] else [False, True])
]


def settings(model="Arrhenius", form=None, interaction=False, compare=False):
    s = deepcopy(SETTINGS)
    s.update(mechanism=model, compare_enabled=compare)
    if form:
        s.update(eyring_form=form, eyring_interaction=interaction)
    for prefix in ["a", "b"] if compare else ["a"]:
        spec = context(s, prefix)[1]
        rows = example(spec, prefix)
        s["mechanism_fits"][key(s, prefix)] = {
            "source": "Fit from data",
            "rows": rows,
            "fit": fit(rows, spec),
        }
    return s


@pytest.mark.parametrize("model,form,interaction", CASES)
def test_censored_likelihood_stationarity_predictions_and_bands(model, form, interaction):
    s = settings(model, form, interaction)
    r = calculate(s)
    d = r.designs[0]
    f = d["fit"]
    data = pd.DataFrame(f["rows"])
    z = design_vector(f, data.Temperature, data.Stress if f["spec"]["kind"] else 1.0)
    eta = np.exp(log_prediction(f, z)[0])
    event = data.Status == "Failed"
    ll = np.sum(
        data.Count
        * np.where(
            event,
            weibull_min.logpdf(data.Time, f["beta"], scale=eta),
            weibull_min.logsf(data.Time, f["beta"], scale=eta),
        )
    )
    assert f["loglik"] == pytest.approx(ll, rel=1e-10)
    g = grad(
        lambda theta: objective(
            theta, z, np.log(data.Time.to_numpy()), event.to_numpy(), data.Count.to_numpy()
        )
    )(np.array(f["theta"]))
    assert np.max(np.abs(g)) / data.Count.sum() < 1e-5
    assert np.linalg.eigvalsh(f["covariance"]).min() > 0
    assert all(v["Lower CI"] < v["Estimate"] < v["Upper CI"] for v in f["parameters"])
    pred = d["predictions"]
    assert d["af"] == pytest.approx(pred[0]["Life (hours)"] / pred[3]["Life (hours)"])
    assert d["projected"] == pytest.approx(pred[0]["Life (hours)"])
    assert all(v["Lower CI"] < v["Life (hours)"] < v["Upper CI"] for v in pred)
    assert any(t.fill == "tonexty" for t in chart(r).data)
    assert not any(t.fill == "tonexty" for t in chart(r, mechanism_fit_ci=False).data)
    assert len(chart(r, mechanism_fit_diagnostics=True).data) == 3
    assert len(chart(r, mechanism_fit_diagnostics=True, mechanism_fit_points=False).data) == 1
    if model == "Generalized Eyring":
        assert any(t.fill == "tonexty" for t in chart(r, eyring_plot_view=VIEWS[1]).data)
    p = d["conditions"]
    zu = design_vector(f, p["use_k"], canonical_stress(f, p))
    lo, hi = interval(f, [0], np.column_stack([zu - zu, np.zeros(1)]))
    assert lo[0] == hi[0] == 1.0
    p["use_k"] = 350.0
    p["use_stress"] = (
        1.0 if model == "Generalized Eyring" else 60.0 if model == "Hallberg–Peck" else 3e5
    )
    assert not extrapolates(f, p)
    s["mission_enabled"] = True
    assert calculate(s).mission["designs"][0]["total_damage"] > 0


def test_eyring_coefficients_recovered_from_deterministic_quantiles():
    s = deepcopy(SETTINGS)
    s.update(mechanism="Generalized Eyring", eyring_interaction=True)
    spec = context(s)[1]
    rows = []
    for temp in [293.15, 333.15, 373.15, 423.15, 473.15]:
        for stress in [0.5, 1.0, 2.0]:
            eta = (
                1000
                * (temp / 373.15) ** -1.2
                * np.exp(0.6 / KB * (1 / temp - 1 / 373.15) + (-0.8 - 60 / temp) * np.log(stress))
            )
            for q in (np.arange(160) + 0.5) / 160:
                t = eta * (-np.log1p(-q)) ** (1 / 2.5)
                limit = eta * 1.1
                rows.append(
                    dict(
                        Time=min(t, limit),
                        Status="Failed" if t <= limit else "Censored",
                        Temperature=temp,
                        Stress=stress,
                        Count=1,
                    )
                )
    f = fit(rows, spec)
    for k, target in dict(ea=0.6, alpha=-1.2, b=-0.8, c=-60.0).items():
        assert f["coefficients"][k] == pytest.approx(target, abs=0.005)
    assert f["beta"] == pytest.approx(2.5, abs=0.025)


@pytest.mark.parametrize("model,form,interaction", [CASES[2], CASES[-1]])
def test_units_preserve_fits_and_convert_time(model, form, interaction):
    s = settings(model, form, interaction, True)
    r = calculate(s)
    old_spec = context(s)[1]
    for prefix in ["a", "b"]:
        for side in ["use", "test"]:
            s[prefix + "_" + side + "_temp"] = float(
                convert_stress(s[prefix + "_" + side + "_temp"], "°C", "°F")
            )
    s["temp_unit"] = "°F"
    s["unit"] = "days"
    if model == "Black’s equation":
        for prefix in ["a", "b"]:
            for side in ["use", "test"]:
                s[prefix + "_" + side + "_j"] = float(
                    convert_stress(s[prefix + "_" + side + "_j"], "A/cm²", "A/mm²")
                )
        s["density_unit"] = "A/mm²"
    else:
        for prefix in ["a", "b"]:
            for field in ["use", "test", "basis"]:
                s[prefix + "_eyring_voltage_" + field] *= 1000
        s["eyring_voltage_unit"] = "mV"
    converted = calculate(s)
    assert context(s)[1] == old_spec
    for a, b in zip(r.designs, converted.designs, strict=False):
        assert a["af"] == pytest.approx(b["af"])
        assert a["projected"] / 24 == pytest.approx(b["projected"])
        assert a["fit"] == b["fit"]
    c, spec = context(s)
    rows = bank(s, "a")["rows"]
    displayed = frame(rows, spec, "°F", "days", c["stress_unit"])
    restored = frame(displayed.to_dict("records"), spec, "°F", "days", c["stress_unit"], False)
    np.testing.assert_allclose(restored.Time, pd.DataFrame(rows).Time)
    np.testing.assert_allclose(restored.Temperature, pd.DataFrame(rows).Temperature)
    np.testing.assert_allclose(restored.Stress, pd.DataFrame(rows).Stress)
    assert converted.designs[0]["af"] != converted.designs[1]["af"]


def test_counts_censored_groups_stale_state_and_source_isolation():
    s = settings()
    spec = context(s)[1]
    rows = bank(s, "a")["rows"]
    weighted = [{**r, "Count": 2} for r in rows]
    f, g = fit(weighted, spec), fit(rows + rows, spec)
    assert f["loglik"] == pytest.approx(g["loglik"], rel=1e-9)
    assert f["coefficients"]["ea"] == pytest.approx(g["coefficients"]["ea"], rel=1e-5)
    assert (
        fit(rows + [dict(Time=100, Status="Censored", Temperature=420, Count=3)], spec)["runouts"]
        > 3
    )
    s["mechanism_fit_confidence"] = 90
    with pytest.raises(ValueError, match="changed"):
        calculate(s)
    s["mechanism_fit_confidence"] = 95
    bank(s, "a")["rows"][0]["Time"] += 1
    with pytest.raises(ValueError, match="changed"):
        calculate(s)
    bank(s, "a")["source"] = "Specified coefficients"
    assert calculate(s).designs[0]["fit"] is None
    s["mechanism"] = "Hallberg–Peck"
    assert active_fit(s, "a") is None
    e = settings(*CASES[-1])
    e["eyring_interaction"] = False
    with pytest.raises(ValueError, match="changed"):
        calculate(e)
    e["eyring_interaction"] = True
    e["a_eyring_voltage_basis"] = 2
    with pytest.raises(ValueError, match="changed"):
        calculate(e)
    e["a_eyring_voltage_basis"] = 1
    e["eyring_stress_type"] = "Current"
    assert active_fit(e, "a") is None


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda rows: [{**r, "Temperature": 300} for r in rows], "Vary"),
        (
            lambda rows: [
                {**r, "Temperature": 300 if r["Temperature"] < 370 else 400} for r in rows
            ],
            "confounded",
        ),
        (lambda rows: [{**r, "Status": "Censored"} for r in rows], "failures"),
        (lambda rows: [{**r, "Time": 0} for r in rows], "Time"),
        (lambda rows: [{**r, "Count": 0.1} for r in rows], "Count"),
        (lambda rows: [{**r, "Status": "unknown"} for r in rows], "outcome"),
    ],
)
def test_invalid_input(mutation, match):
    s = deepcopy(SETTINGS)
    s.update(mechanism="Generalized Eyring", eyring_form=FORMS[0])
    spec = context(s)[1]
    with pytest.raises(ValueError, match=match):
        fit(mutation(example(spec)), spec)


def test_mixed_sources_snapshots_report_without_optimizer(monkeypatch):
    s = settings("Hallberg–Peck", compare=True)
    bank(s, "b")["source"] = "Specified coefficients"
    r = calculate(s)
    assert r.designs[1]["fit"] is None
    assert chart(r, selected="Design B", show_comparison=False, mechanism_fit_diagnostics=True).data
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    assert unpack(payload).designs == r.designs
    monkeypatch.setattr("mechanism_fitting.fit", lambda *a: pytest.fail("Never refit reports"))
    run = {
        "id": "mechanism-fit-test",
        "created_at": now(),
        "analysis_name": "Fitted humidity model",
        "dataset_name": "Observations",
        "settings": s,
        "view": {**VIEW, "mechanism_fit_diagnostics": True},
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    _html, pdf = build_report("Mechanism fit", [run])
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for word in [
        "Weibull MLE",
        "fitted coefficients",
        "life predictions",
        "observations",
        "Lower CI",
    ]:
        assert word in text
    assert "Fitted thermal" not in text
    assert all("Coefficients are specified point values" not in n for n in result_notes(r))


def test_ui_fit_switch_models_units_confidence_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    by_label(app.selectbox, "Analysis type").set_value("physics_mechanism").run()
    by_label(app.selectbox, "Coefficient source").set_value("Fit from data").run()
    assert app.error and not app.metric and not app.exception
    by_label(app.button, "Load synthetic mechanism example").click().run()
    by_label(app.button, "Fit mechanism model").click().run()
    assert not app.error and not app.exception
    af = app.session_state.result.designs[0]["af"]
    by_label(app.selectbox, "Time unit").set_value("days").run()
    by_label(app.selectbox, "Temperature unit").set_value("°F").run()
    assert not app.error and app.session_state.result.designs[0]["af"] == pytest.approx(af)
    by_label(app.checkbox, "Observed vs predicted plot").check().run()
    by_label(app.number_input, "Fit confidence (%)").set_value(90.0).run()
    assert app.error and not app.metric
    by_label(app.button, "Fit mechanism model").click().run()
    by_label(app.selectbox, "Mechanism model").set_value("Generalized Eyring").run()
    by_label(app.selectbox, "Coefficient source").set_value("Fit from data").run()
    by_label(app.checkbox, "Temperature–stress interaction").check().run()
    by_label(app.button, "Load synthetic mechanism example").click().run()
    by_label(app.button, "Fit mechanism model").click().run()
    assert not app.error and not app.exception
    by_label(app.selectbox, "Secondary stress unit").set_value("mV").run()
    assert not app.error
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    by_label(app.selectbox, "Coefficient source").set_value("Fit from data").run()
    by_label(app.button, "Load synthetic mechanism example").click().run()
    by_label(app.button, "Fit mechanism model").click().run()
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
    monkeypatch.setattr("mechanism_fitting.fit", lambda *a: pytest.fail("Reopening uses saved fit"))
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and reopened.metric
