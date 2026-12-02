import io
import json
from copy import deepcopy

import numpy as np
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, navigate

from mechanism_models import (
    KB,
    SETTINGS,
    VIEW,
    calculate,
    chart,
    pack_result,
    prepare_alt,
    unpack_result,
)
from projects import ProjectStore, import_project_archive, now
from reports import build_report
from snapshots import pack, unpack
from stress_units import convert_stress
from thermal_cycling import MODELS, VIEWS, log_af


def settings(**changes):
    s = deepcopy(SETTINGS)
    s.update(mechanism=MODELS[1])
    s.update(changes)
    return s


def test_norris_landzberg_known_formula_sign_and_elapsed_time():
    s = settings(
        thermal_temp_unit="K",
        a_thermal_use_min=250.0,
        a_thermal_use_max=300.0,
        a_thermal_test_min=300.0,
        a_thermal_test_max=400.0,
        a_thermal_use_frequency=1.0,
        a_thermal_test_frequency=8.0,
        a_thermal_n_nl=2.0,
        a_thermal_m=1 / 3,
        a_thermal_ea=1000 * KB,
        thermal_reference_enabled=True,
        a_thermal_reference_cycles=2000.0,
    )
    r = calculate(s)
    d = r.designs[0]
    expected = 4 * 0.5 * np.exp(1000 * (1 / 300 - 1 / 400))
    assert d["af"] == pytest.approx(expected, rel=1e-12)
    assert d["time_af"] == pytest.approx(expected * 8)
    assert d["equivalent"] == pytest.approx(1000 * expected)
    assert d["required"] == pytest.approx(10000 / expected)
    assert d["test_hours"] == pytest.approx(d["required"] / 8)
    assert d["use_hours"] == pytest.approx(d["equivalent"])
    assert d["projected"] == pytest.approx(2000 * expected)
    assert d["projected_hours"] == pytest.approx(d["projected"])
    # Higher test frequency reduces damage per cycle with this positive-m convention.
    s["a_thermal_test_frequency"] = 64.0
    faster = calculate(s).designs[0]
    assert faster["af"] == pytest.approx(d["af"] / 2)
    assert faster["time_af"] == pytest.approx(d["time_af"] * 4)


@pytest.mark.parametrize("model", MODELS)
def test_identity_reciprocity_and_equivalent_duration(model):
    s = settings(mechanism=model)
    d = calculate(s).designs[0]
    for end in ["min", "max", "frequency"]:
        a, b = "a_thermal_use_" + end, "a_thermal_test_" + end
        s[a], s[b] = s[b], s[a]
    reverse = calculate(s).designs[0]
    assert reverse["af"] == pytest.approx(1 / d["af"])
    assert reverse["time_af"] == pytest.approx(1 / d["time_af"])
    for end in ["min", "max", "frequency"]:
        s["a_thermal_test_" + end] = s["a_thermal_use_" + end]
    same = calculate(s).designs[0]
    assert same["af"] == pytest.approx(1) and same["time_af"] == pytest.approx(1)


def test_coffin_manson_ignores_absolute_temperature_and_frequency_in_cycles():
    s = settings(mechanism=MODELS[0], a_thermal_n_cm=2.0)
    d = calculate(s).designs[0]
    assert d["af"] == pytest.approx((165 / 40) ** 2)
    s.update(
        a_thermal_test_min=0.0,
        a_thermal_test_max=165.0,
        a_thermal_test_frequency=10.0,
        a_thermal_ea=float("nan"),
    )
    changed = calculate(s).designs[0]
    assert changed["af"] == pytest.approx(d["af"]) and changed["time_af"] == pytest.approx(
        d["time_af"] * 5
    )
    s["mechanism"] = MODELS[1]
    s.update(a_thermal_n_nl=2.0, a_thermal_m=0.0, a_thermal_ea=0.0)
    assert calculate(s).designs[0]["af"] == pytest.approx(d["af"])


@pytest.mark.parametrize("unit", ["K", "°F"])
def test_temperature_offsets_and_range_units_preserve_results(unit):
    s = settings(compare_enabled=True)
    r = calculate(s)
    for prefix in ["a", "b"]:
        for side in ["use", "test"]:
            for end in ["min", "max"]:
                k = prefix + "_thermal_" + side + "_" + end
                s[k] = float(convert_stress(s[k], "°C", unit))
    s["thermal_temp_unit"] = unit
    converted = calculate(s)
    for a, b in zip(r.designs, converted.designs, strict=False):
        assert a["af"] == pytest.approx(b["af"], rel=1e-12)
    f = chart(converted)
    ratio = 1.8 if unit == "°F" else 1.0
    np.testing.assert_allclose(np.asarray(f.data[0].x), np.asarray(chart(r).data[0].x) * ratio)
    np.testing.assert_allclose(np.asarray(f.data[0].y), np.asarray(chart(r).data[0].y), rtol=1e-12)


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"a_thermal_use_min": 60.0}, "exceed"),
        ({"a_thermal_test_max": -100.0}, "exceed"),
        ({"a_thermal_test_min": -273.15}, "absolute zero"),
        ({"a_thermal_test_frequency": 0.0}, "frequency"),
        ({"a_thermal_ea": float("nan")}, "energy"),
        ({"a_thermal_m": -1.0}, "exponent"),
        ({"thermal_test_cycles": -1.0}, "Test cycles"),
        ({"thermal_reference_enabled": True, "a_thermal_reference_cycles": 0.0}, "Reference"),
        (
            {
                "thermal_temp_unit": "K",
                "a_thermal_use_min": 0.01,
                "a_thermal_use_max": 0.02,
                "a_thermal_test_min": 300.0,
                "a_thermal_test_max": 400.0,
                "a_thermal_ea": 10.0,
            },
            "numerical range",
        ),
    ],
)
def test_invalid_thermal_inputs(changes, match):
    with pytest.raises(ValueError, match=match):
        calculate(settings(**changes))


def test_zero_exposure_no_reference_and_no_incorrect_alt_mapping():
    s = settings(
        thermal_test_cycles=0.0, thermal_target_cycles=0.0, a_thermal_reference_cycles=float("nan")
    )
    r = calculate(s)
    d = r.designs[0]
    assert d["equivalent"] == d["required"] == d["use_hours"] == d["test_hours"] == 0.0
    assert d["projected"] is None
    with pytest.raises(ValueError, match="not available"):
        prepare_alt({}, {"settings": s})


def test_sweep_saved_results_and_report(monkeypatch):
    s = settings(compare_enabled=True, thermal_reference_enabled=True)
    r = calculate(s)
    assert r.designs[0]["af"] != r.designs[1]["af"]
    for view in VIEWS:
        f = chart(r, selected="Design B", show_comparison=False, thermal_plot_view=view)
        assert all("Design B" in tr.name for tr in f.data)
        assert np.isfinite(np.asarray(f.data[0].y)).all()
        p = r.designs[1]["conditions"]
        x = np.asarray(f.data[0].x)
        expected = (
            np.exp(log_af(p, test_frequency=x))
            if view == VIEWS[1]
            else np.exp(log_af(p, test_range=x))
        )
        np.testing.assert_allclose(f.data[0].y, expected)
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    assert unpack(payload).designs == r.designs
    monkeypatch.setattr("thermal_cycling.calculate", lambda *a: pytest.fail("Use saved result"))
    run = {
        "id": "thermal-test",
        "created_at": now(),
        "analysis_name": "Thermal cycling comparison",
        "dataset_name": "Specified cycle conditions",
        "settings": s,
        "view": {**VIEW, "thermal_plot_view": VIEWS[1]},
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    _html, pdf = build_report("Mechanisms", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for expected in [
        "Norris",
        "Design B",
        "Cycle acceleration factor",
        "Elapsed-time",
        "Reference test life",
    ]:
        assert expected in text
    assert "source data" not in text.lower()


def test_legacy_mechanism_snapshot_chart_still_opens_without_new_view_key():
    s = deepcopy(SETTINGS)
    r = calculate(s)
    payload = pack_result(r)
    restored = unpack_result(payload)
    old_view = {k: v for k, v in VIEW.items() if k != "thermal_plot_view"}
    assert chart(restored, **old_view).data[0].y is not None


def test_ui_design_model_units_preserve_legacy_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    by_label(app.selectbox, "Analysis type").set_value("physics_mechanism").run()
    by_label(app.number_input, "Test exposure").set_value(321.0).run()
    by_label(app.selectbox, "Temperature unit").set_value("K").run()
    by_label(app.selectbox, "Mechanism model").set_value(MODELS[1]).run()
    assert not app.error and not app.exception
    assert by_label(app.selectbox, "Thermal temperature unit").value == "°C"
    assert not any(b.label == "Fit this model from test data →" for b in app.button)
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    by_label(app.number_input, "Frequency exponent m").set_value(0.2).run()
    before = app.session_state.result.designs[1]["af"]
    by_label(app.selectbox, "Thermal temperature unit").set_value("°F").run()
    assert by_label(app.number_input, "Test maximum (°F)").value == pytest.approx(257.0)
    assert app.session_state.result.designs[1]["af"] == pytest.approx(before, rel=1e-12)
    by_label(app.checkbox, "Project cycle life from a reference").check().run()
    by_label(app.number_input, "Reference life at test conditions (cycles)").set_value(1800.0).run()
    by_label(app.selectbox, "Chart").set_value(VIEWS[1]).run()
    by_label(app.selectbox, "Displayed design").set_value("Design A").run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    assert by_label(app.number_input, "Frequency exponent m").value == 0.2
    assert by_label(app.number_input, "Reference life at test conditions (cycles)").value == 1800.0
    by_label(app.selectbox, "Mechanism model").set_value(MODELS[0]).run()
    by_label(app.number_input, "Temperature-range exponent n").set_value(2.8).run()
    by_label(app.selectbox, "Mechanism model").set_value("Arrhenius").run()
    assert by_label(app.number_input, "Test exposure").value == 321.0
    assert by_label(app.selectbox, "Temperature unit").value == "K"
    assert by_label(app.number_input, "Test temperature (K)").value == pytest.approx(358.15)
    by_label(app.selectbox, "Mechanism model").set_value(MODELS[1]).run()
    assert by_label(app.number_input, "Frequency exponent m").value == 0.2
    assert by_label(app.selectbox, "Chart").value == VIEWS[1]
    by_label(app.number_input, "Use maximum (°F)").set_value(10.0).run()
    assert app.error and not app.metric and not app.exception
    by_label(app.number_input, "Use maximum (°F)").set_value(140.0).run()
    assert not app.error and not app.exception
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    run_id = doc["analyses"][-1]["last_run_id"]
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == store.get_run(run_id)
    monkeypatch.setattr(
        "thermal_cycling.calculate", lambda *a: pytest.fail("Reopening must use stored results")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and reopened.metric
