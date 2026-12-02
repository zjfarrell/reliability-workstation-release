import io
import json
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, navigate

from mechanism_models import (
    KB,
    MODELS,
    SETTINGS,
    VIEW,
    calculate,
    chart,
    physical_parameters,
    prepare_alt,
)
from projects import (
    ProjectStore,
    change_physics_mode,
    import_project_archive,
    new_analysis,
    new_project,
    now,
)
from reports import build_report
from snapshots import pack, unpack
from stress_units import convert_stress


def settings(**changes):
    s = deepcopy(SETTINGS)
    s.update(changes)
    return s


@pytest.mark.parametrize("model", MODELS[:3])
def test_af_direction_reciprocity_equal_conditions_and_exposure(model):
    s = settings(mechanism=model, reference_enabled=True)
    r = calculate(s)
    d = r.designs[0]
    expected = np.exp(0.7 / KB * (1 / 298.15 - 1 / 358.15))
    if model == "Hallberg–Peck":
        expected *= (85 / 60) ** 3
    elif model == "Black’s equation":
        expected *= 5**2
    assert d["af"] == pytest.approx(expected, rel=1e-12)
    assert d["equivalent"] == pytest.approx(1000 * expected)
    assert d["required"] == pytest.approx(10000 / expected)
    assert d["projected"] == pytest.approx(1000 * expected)
    for key in ["temp", "rh", "j"]:
        s["a_use_" + key], s["a_test_" + key] = s["a_test_" + key], s["a_use_" + key]
    reversed = calculate(s)
    assert reversed.designs[0]["af"] == pytest.approx(1 / expected) and reversed.notices
    for key in ["temp", "rh", "j"]:
        s["a_use_" + key] = s["a_test_" + key]
    assert calculate(s).designs[0]["af"] == pytest.approx(1.0)


def test_arrhenius_native_example_and_no_reference_no_absolute_life():
    from reliability.PoF import acceleration_factor

    s = settings(a_ea_arrhenius=0.5, a_test_temp=125.0)
    native = acceleration_factor(T_use=25, T_acc=125, Ea=0.5, print_results=False)
    assert calculate(s).designs[0]["af"] == pytest.approx(native.AF, rel=0.001)
    s["a_reference_life"] = float("nan")
    r = calculate(s)
    assert r.designs[0]["projected"] is None and "Projected use life" not in r.comparison
    s.update(test_exposure=0.0, target_exposure=0.0)
    r = calculate(s)
    assert r.designs[0]["equivalent"] == r.designs[0]["required"] == 0.0
    assert (
        chart(r, plot_view="Equivalent exposure vs test temperature").layout.yaxis.type == "linear"
    )


@pytest.mark.parametrize("unit", ["K", "°F"])
def test_temperature_and_current_density_conversion_preserve_results(unit):
    s = settings(mechanism="Black’s equation", compare_enabled=True)
    r = calculate(s)
    for prefix in ["a", "b"]:
        for side in ["use", "test"]:
            key = prefix + "_" + side + "_temp"
            s[key] = float(convert_stress(s[key], "°C", unit))
            key = prefix + "_" + side + "_j"
            s[key] = float(convert_stress(s[key], "A/cm²", "A/mm²"))
    s.update(temp_unit=unit, density_unit="A/mm²")
    converted = calculate(s)
    assert float(convert_stress(1.0, "A/mm²", "A/cm²")) == 100.0
    for a, b in zip(r.designs, converted.designs, strict=False):
        assert a["af"] == pytest.approx(b["af"], rel=1e-12)
    assert chart(converted).layout.xaxis.title.text == "Test temperature (" + unit + ")"


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"a_use_temp": -273.15}, "absolute zero"),
        ({"a_test_temp": float("nan")}, "range"),
        ({"mechanism": "Hallberg–Peck", "a_use_rh": 0}, "humidity"),
        ({"mechanism": "Hallberg–Peck", "a_test_rh": 101}, "humidity"),
        ({"mechanism": "Black’s equation", "a_use_j": 0}, "current density"),
        ({"a_ea_arrhenius": -1}, "energy"),
        ({"a_ea_arrhenius": 10.0, "a_use_temp": -273.14}, "numerical range"),
        ({"reference_enabled": True, "a_reference_life": 0}, "Reference life"),
        ({"test_exposure": -1}, "exposure"),
    ],
)
def test_invalid_inputs_and_overflow(changes, match):
    with pytest.raises(ValueError, match=match):
        calculate(settings(**changes))


def test_saved_snapshot_report_comparison_and_chart(monkeypatch):
    s = settings(mechanism="Hallberg–Peck", compare_enabled=True, reference_enabled=True)
    r = calculate(s)
    assert r.designs[0]["af"] != r.designs[1]["af"]
    for mode in [VIEW["plot_view"], "Equivalent exposure vs test temperature"]:
        fig = chart(r, plot_view=mode, selected="Design B", show_comparison=False)
        assert all("Design B" in tr.name for tr in fig.data)
        assert all(np.isfinite(np.asarray(tr.y)).all() for tr in fig.data)
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    assert unpack(payload).designs == r.designs
    monkeypatch.setattr(
        "mechanism_models.calculate", lambda *a: pytest.fail("Reopening must not recalculate")
    )
    run = {
        "id": "mechanism-test",
        "created_at": now(),
        "analysis_name": "Humidity comparison",
        "dataset_name": "Specified coefficients",
        "settings": s,
        "view": VIEW,
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    html, pdf = build_report("Mechanisms", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for expected in ["Hallberg", "Design A", "Design B", "Activation energy", "Projected use life"]:
        assert expected in text
    assert "source data" not in text.lower() and b"Humidity comparison" in html


@pytest.mark.parametrize(
    "model,kind,second",
    [(MODELS[0], "alt", None), (MODELS[1], "alt_dual", "%RH"), (MODELS[2], "alt_dual", "A/cm²")],
)
def test_linked_alt_preserves_other_work_and_reuses_draft(model, kind, second):
    doc = new_project("Mechanisms", pd.DataFrame(columns=["Time", "Status"]), "physics_mechanism")
    source = doc["analyses"][0]
    source["settings"]["mechanism"] = model
    before = deepcopy(source["settings"])
    existing = new_analysis(doc["datasets"][0]["id"], "My existing ALT", "alt")
    doc["analyses"].append(existing)
    original = deepcopy(existing)
    target = prepare_alt(doc, source)
    assert target["workspace"] == kind and target["settings"].get("stress_unit2") == second
    assert (
        target["settings"]["stress_type"] == "Temperature"
        and existing == original
        and source["settings"] == before
    )
    assert next(d for d in doc["datasets"] if d["id"] == target["dataset_id"])["rows"] == []
    target["settings"]["models"] = (
        ["Weibull / Exponential"] if kind == "alt" else ["Weibull / Power Exponential"]
    )
    assert prepare_alt(doc, source) is target and len(doc["analyses"]) == 3
    change_physics_mode(doc, source, "physics")
    change_physics_mode(doc, source, "physics_mechanism")
    assert source["settings"] == before and prepare_alt(doc, source) is target


def test_physical_parameter_transform_sign_intervals_and_conditions():
    table = pd.DataFrame(
        {
            "Parameter": ["a", "n"],
            "Point Estimate": [0.7 / KB, -3.0],
            "Standard Error": [100.0, 0.2],
            "Lower CI": [0.6 / KB, -3.4],
            "Upper CI": [0.8 / KB, -2.6],
        }
    )
    m = SimpleNamespace(
        relationship="Power Exponential", parameters={"a": 0.7 / KB, "n": -3.0}, results=table
    )
    name, t = physical_parameters(m, "°C", "%RH")
    assert name == "Hallberg–Peck"
    np.testing.assert_allclose(t["Point Estimate"], [0.7, 3.0])
    np.testing.assert_allclose(t["Lower CI"], [0.6, 2.6])
    np.testing.assert_allclose(t["Upper CI"], [0.8, 3.4])
    assert physical_parameters(m, "K", "A/cm²")[0] == "Black’s equation"
    assert physical_parameters(m, "V", "%RH")[0] is None
    assert physical_parameters(m, "K", "A")[0] is None
    m.relationship = "Exponential"
    assert physical_parameters(m, "K")[0] == "Arrhenius"


def test_fitted_black_equation_af_matches_existing_alt_engine():
    from alt import dual_example, fit_alt

    data = dual_example()
    data["Stress2"] *= 1e4
    r = fit_alt(data, ["Weibull / Power Exponential"], stress_unit="°C", stress_unit2="A/cm²")
    m = next(iter(r.fits.values()))
    name, t = physical_parameters(m, "°C", "A/cm²")
    assert name == "Black’s equation"
    ea, n = t["Point Estimate"]
    use = np.array([333.15, 5e5])
    test = np.array([383.15, 8e5])
    predicted = float(np.exp(m.loglife(use)[0] - m.loglife(test)[0]))
    expected = np.exp(ea / KB * (1 / use[0] - 1 / test[0])) * (test[1] / use[1]) ** n
    assert predicted == pytest.approx(expected, rel=1e-10)


def test_ui_model_design_unit_persistence_reference_link_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    by_label(app.selectbox, "Analysis type").set_value("physics_mechanism").run()
    assert not app.exception and not app.error and len(app.metric) == 3
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    by_label(app.number_input, "Activation energy Ea (eV)").set_value(0.6).run()
    by_label(app.selectbox, "Mechanism model").set_value("Hallberg–Peck").run()
    by_label(app.number_input, "Humidity exponent n").set_value(2.5).run()
    by_label(app.selectbox, "Mechanism model").set_value("Black’s equation").run()
    by_label(app.number_input, "Current-density exponent n").set_value(1.9).run()
    before = app.session_state.result.designs[1]["af"]
    by_label(app.selectbox, "Temperature unit").set_value("K").run()
    assert by_label(app.number_input, "Use temperature (K)").value == pytest.approx(298.15)
    by_label(app.selectbox, "Current-density unit").set_value("A/mm²").run()
    assert by_label(app.number_input, "Use current density (A/mm²)").value == 2000.0
    assert app.session_state.result.designs[1]["af"] == pytest.approx(before, rel=1e-12)
    by_label(app.checkbox, "Project life from a reference").check().run()
    assert len(app.metric) == 4
    by_label(app.number_input, "Reference life at test conditions (hours)").set_value(1500.0).run()
    by_label(app.selectbox, "Displayed design").set_value("Design A").run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    assert by_label(app.number_input, "Current-density exponent n").value == 1.9
    assert by_label(app.number_input, "Reference life at test conditions (hours)").value == 1500.0
    by_label(app.selectbox, "Mechanism model").set_value("Hallberg–Peck").run()
    assert by_label(app.number_input, "Humidity exponent n").value == 2.5
    by_label(app.selectbox, "Mechanism model").set_value("Arrhenius").run()
    assert by_label(app.number_input, "Activation energy Ea (eV)").value == 0.6
    by_label(app.selectbox, "Mechanism model").set_value("Black’s equation").run()
    by_label(app.number_input, "Use temperature (K)").set_value(0.0).run()
    assert app.error and not app.metric and not app.exception
    by_label(app.number_input, "Use temperature (K)").set_value(298.15).run()
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    source = doc["analyses"][-1]
    run_id = source["last_run_id"]
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == store.get_run(run_id)
    by_label(app.button, "Fit this model from test data →").click().run()
    assert not app.exception
    assert by_label(app.selectbox, "Stress 2 type").value == "Current density"
    assert by_label(app.selectbox, "Stress 2 unit").value == "A/mm²"
    navigate(app, "physics")
    assert not app.exception and not app.error and len(app.metric) == 4
    monkeypatch.setattr(
        "mechanism_models_ui.calculate", lambda *a: pytest.fail("Reopen must use snapshot")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and len(reopened.metric) == 4
