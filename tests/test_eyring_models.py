import io
import json
from copy import deepcopy

import numpy as np
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, navigate

from eyring_models import FORMS, MODEL, STRESSES, VIEWS, log_af
from mechanism_models import KB, SETTINGS, VIEW, calculate, chart, prepare_alt
from projects import ProjectStore, import_project_archive, now
from reports import build_report
from snapshots import pack, unpack
from stress_units import convert_stress


def settings(**changes):
    s = deepcopy(SETTINGS)
    s.update(mechanism=MODEL)
    s.update(changes)
    return s


@pytest.mark.parametrize("form", FORMS)
def test_life_ratio_matches_independent_nist_equation(form):
    s = settings(
        eyring_form=form,
        temp_unit="K",
        a_use_temp=300.0,
        a_test_temp=400.0,
        a_eyring_alpha=-1.5,
        a_eyring_ea=1000 * KB,
        eyring_interaction=True,
        a_eyring_voltage_use=2.0,
        a_eyring_voltage_test=6.0,
        a_eyring_voltage_basis=2.0,
        a_eyring_voltage_b_power=-0.7,
        a_eyring_voltage_b_exponential=-0.7,
        a_eyring_voltage_c_power=120.0,
        a_eyring_voltage_c_exponential=120.0,
        reference_enabled=True,
        a_reference_life=50.0,
    )

    def life(t, stress):
        g = 0.0 if form == FORMS[0] else np.log(stress / 2.0) if form == FORMS[1] else stress / 2.0
        return 7.0 * t ** (-1.5) * np.exp(1000 / t + (-0.7 + 120 / t) * g)

    expected = life(300.0, 2.0) / life(400.0, 6.0)
    d = calculate(s).designs[0]
    assert d["af"] == pytest.approx(expected, rel=1e-12)
    assert d["projected"] == pytest.approx(50 * expected)
    assert d["equivalent"] == pytest.approx(1000 * expected)
    assert d["required"] == pytest.approx(10000 / expected)
    s["a_use_temp"], s["a_test_temp"] = s["a_test_temp"], s["a_use_temp"]
    s["a_eyring_voltage_use"], s["a_eyring_voltage_test"] = (
        s["a_eyring_voltage_test"],
        s["a_eyring_voltage_use"],
    )
    assert calculate(s).designs[0]["af"] == pytest.approx(1 / expected)
    s["a_use_temp"] = s["a_test_temp"]
    s["a_eyring_voltage_use"] = s["a_eyring_voltage_test"]
    assert calculate(s).designs[0]["af"] == pytest.approx(1.0)


def test_special_cases_reduce_to_arrhenius_peck_and_classical_eyring():
    s = settings(eyring_form=FORMS[0], a_eyring_alpha=0.0)
    assert calculate(s).designs[0]["af"] == pytest.approx(
        calculate({**s, "mechanism": "Arrhenius"}).designs[0]["af"]
    )
    s.update(a_eyring_alpha=-1.0)
    expected = (358.15 / 298.15) * np.exp(0.7 / KB * (1 / 298.15 - 1 / 358.15))
    assert calculate(s).designs[0]["af"] == pytest.approx(expected)
    s.update(
        eyring_form=FORMS[1],
        eyring_stress_type="Humidity",
        a_eyring_alpha=0.0,
        a_eyring_rh_b_power=-3.0,
    )
    assert calculate(s).designs[0]["af"] == pytest.approx(
        calculate({**s, "mechanism": "Hallberg–Peck"}).designs[0]["af"]
    )


@pytest.mark.parametrize("form", FORMS[1:])
def test_unit_invariance_interaction_and_normalization(form):
    s = settings(eyring_form=form, eyring_interaction=True, compare_enabled=True)
    r = calculate(s)
    for prefix in ["a", "b"]:
        for side in ["use", "test"]:
            key = prefix + "_" + side + "_temp"
            s[key] = float(convert_stress(s[key], "°C", "°F"))
        for field in ["use", "test", "basis"]:
            s[prefix + "_eyring_voltage_" + field] *= 1000
    s.update(temp_unit="°F", eyring_voltage_unit="mV")
    converted = calculate(s)
    for a, b in zip(r.designs, converted.designs, strict=False):
        assert a["af"] == pytest.approx(b["af"], rel=1e-12)
    code = "power" if form == FORMS[1] else "exponential"
    # An actual normalization change needs coefficient reparameterization.
    s = settings(eyring_form=form, eyring_interaction=True)
    before = calculate(s).designs[0]["af"]
    s["a_eyring_voltage_basis"] *= 2
    if code == "power":
        s["a_eyring_ea"] += s["a_eyring_voltage_c_power"] * KB * np.log(2.0)
    else:
        s["a_eyring_voltage_b_exponential"] *= 2
        s["a_eyring_voltage_c_exponential"] *= 2
    assert calculate(s).designs[0]["af"] == pytest.approx(before)


def test_disabled_terms_are_ignored_and_signed_af_below_one_supported():
    s = settings(a_eyring_voltage_c_power=float("nan"))
    assert np.isfinite(calculate(s).designs[0]["af"])
    s.update(eyring_form=FORMS[0], a_eyring_voltage_use=-1.0, a_eyring_voltage_b_power=float("nan"))
    assert np.isfinite(calculate(s).designs[0]["af"])
    s = settings(a_eyring_ea=0.0, a_eyring_alpha=0.0, a_eyring_voltage_b_power=2.0)
    r = calculate(s)
    assert r.designs[0]["af"] == pytest.approx(0.25) and r.notices
    s.update(test_exposure=0.0, target_exposure=0.0, a_reference_life=float("nan"))
    d = calculate(s).designs[0]
    assert d["equivalent"] == d["required"] == 0.0 and d["projected"] is None
    assert chart(calculate(s), eyring_plot_view=VIEWS[2]).layout.yaxis.type == "linear"


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"a_use_temp": -273.15}, "absolute zero"),
        ({"a_eyring_alpha": float("nan")}, "exponent"),
        ({"a_eyring_voltage_basis": 0.0}, "normalization"),
        ({"a_eyring_voltage_use": 0.0}, "Voltage"),
        ({"eyring_stress_type": "Humidity", "a_eyring_rh_test": 101.0}, "Humidity"),
        (
            {
                "eyring_stress_type": "Humidity",
                "eyring_rh_unit": "RH fraction",
                "a_eyring_rh_test": 1.1,
            },
            "Humidity",
        ),
        ({"eyring_interaction": True, "a_eyring_voltage_c_power": float("nan")}, "coefficient"),
        ({"eyring_voltage_unit": "W"}, "unit"),
        ({"eyring_form": "Unknown"}, "form"),
        ({"eyring_form": FORMS[2], "a_eyring_voltage_basis": 1e-12}, "numerical range"),
        ({"reference_enabled": True, "a_reference_life": 0.0}, "Reference"),
    ],
)
def test_invalid_inputs_and_overflow(changes, match):
    with pytest.raises(ValueError, match=match):
        calculate(settings(**changes))


def test_stress_catalog_and_chart_sweeps():
    for kind in STRESSES:
        s = settings(eyring_stress_type=kind, eyring_interaction=True, compare_enabled=True)
        r = calculate(s)
        assert r.designs[0]["af"] != r.designs[1]["af"]
        for view in VIEWS:
            f = chart(r, selected="Design B", show_comparison=False, eyring_plot_view=view)
            assert all("Design B" in tr.name for tr in f.data)
            x = np.asarray(f.data[0].x)
            p = r.designs[1]["conditions"]
            logs = (
                log_af(p, test_stress=x)
                if view == VIEWS[1]
                else log_af(p, test_k=convert_stress(x, "°C", "K"))
            )
            expected = np.exp(logs) * (s["test_exposure"] if view == VIEWS[2] else 1.0)
            np.testing.assert_allclose(f.data[0].y, expected)
            if kind == "Humidity" and view == VIEWS[1]:
                assert max(x) <= 100.0
    with pytest.raises(ValueError, match="not available"):
        prepare_alt({}, {"settings": s})


def test_saved_result_report_and_legacy_view(monkeypatch):
    s = settings(compare_enabled=True, eyring_interaction=True, reference_enabled=True)
    r = calculate(s)
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    assert unpack(payload).designs == r.designs
    monkeypatch.setattr(
        "eyring_models.calculate", lambda *a: pytest.fail("Report must use saved result")
    )
    run = {
        "id": "eyring-test",
        "created_at": now(),
        "analysis_name": "Eyring comparison",
        "dataset_name": "Specified conditions",
        "settings": s,
        "view": {**VIEW, "eyring_plot_view": VIEWS[1]},
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    _html, pdf = build_report("Mechanisms", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for expected in [
        "Generalized Eyring",
        "Temperature + power stress",
        "Design B",
        "Normalization S0",
        "Interaction coefficient",
        "Projected use life",
    ]:
        assert expected in text
    assert "source data" not in text.lower()
    old = deepcopy(SETTINGS)
    old["mechanism"] = "Arrhenius"
    assert chart(calculate(old), **{k: v for k, v in VIEW.items() if k != "eyring_plot_view"}).data


def test_ui_switching_units_hidden_inputs_autosave_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    by_label(app.selectbox, "Analysis type").set_value("physics_mechanism").run()
    by_label(app.selectbox, "Mechanism model").set_value(MODEL).run()
    assert not app.exception and not app.error
    assert not any(b.label == "Fit this model from test data →" for b in app.button)
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    by_label(app.checkbox, "Temperature–stress interaction").check().run()
    by_label(app.number_input, "Interaction coefficient C (K)").set_value(-80.0).run()
    before = app.session_state.result.designs[1]["af"]
    by_label(app.selectbox, "Secondary stress unit").set_value("mV").run()
    assert by_label(app.number_input, "Use voltage (mV)").value == 5000.0
    assert by_label(app.number_input, "Stress normalization S₀ (mV)").value == 1000.0
    assert app.session_state.result.designs[1]["af"] == pytest.approx(before)
    by_label(app.selectbox, "Temperature unit").set_value("K").run()
    assert app.session_state.result.designs[1]["af"] == pytest.approx(before)
    by_label(app.selectbox, "Secondary stress").set_value("Humidity").run()
    by_label(app.selectbox, "Secondary stress unit").set_value("RH fraction").run()
    assert by_label(app.number_input, "Use humidity (RH fraction)").value == 0.6
    by_label(app.number_input, "Use humidity (RH fraction)").set_value(0.5).run()
    by_label(app.selectbox, "Secondary stress").set_value("Voltage").run()
    assert by_label(app.number_input, "Interaction coefficient C (K)").value == -80.0
    assert by_label(app.number_input, "Use voltage (mV)").value == 5000.0
    by_label(app.selectbox, "Eyring form").set_value(FORMS[2]).run()
    by_label(app.number_input, "Stress coefficient B").set_value(-0.3).run()
    by_label(app.selectbox, "Chart").set_value(VIEWS[1]).run()
    by_label(app.selectbox, "Eyring form").set_value(FORMS[0]).run()
    assert by_label(app.selectbox, "Chart").value == VIEWS[0] and not app.exception
    by_label(app.selectbox, "Eyring form").set_value(FORMS[2]).run()
    assert by_label(app.number_input, "Stress coefficient B").value == -0.3
    by_label(app.selectbox, "Displayed design").set_value("Design A").run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    assert by_label(app.number_input, "Stress coefficient B").value == -0.3
    by_label(app.selectbox, "Mechanism model").set_value("Norris–Landzberg").run()
    by_label(app.selectbox, "Mechanism model").set_value(MODEL).run()
    assert not app.exception and not app.error
    by_label(app.number_input, "Use temperature (K)").set_value(0.0).run()
    assert app.error and not app.metric and not app.exception
    by_label(app.number_input, "Use temperature (K)").set_value(298.15).run()
    by_label(app.checkbox, "Project life from a reference").check().run()
    by_label(app.number_input, "Reference life at test conditions (hours)").set_value(1500.0).run()
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    run_id = doc["analyses"][-1]["last_run_id"]
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == store.get_run(run_id)
    monkeypatch.setattr(
        "eyring_models.calculate", lambda *a: pytest.fail("Reopening must use saved results")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and len(reopened.metric) == 4
