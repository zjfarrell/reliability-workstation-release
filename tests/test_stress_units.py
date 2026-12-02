from copy import deepcopy

import numpy as np
import pytest
from test_app import analysis_app, by_label, navigate

from alt import (
    ALT_SETTINGS,
    ALT_VIEW,
    DUAL_SETTINGS,
    DUAL_VIEW,
    alt_example,
    dual_example,
    fit_alt,
    stress_values,
)
from alt_plots import alt_chart
from alt_reports import alt_report_sections
from projects import (
    ProjectStore,
    change_stress_unit,
    fingerprint,
    frame_rows,
    new_analysis,
    new_project,
    project_root,
)
from snapshots import pack
from stress_units import convert_stress, stress_label


@pytest.mark.parametrize(
    "source,target,entered,expected",
    [
        ("°C", "°F", 100.0, 212.0),
        ("°F", "K", 32.0, 273.15),
        ("%RH", "RH fraction", 85.0, 0.85),
        ("V", "mV", 12.0, 12000.0),
        ("kV", "V", 1.0, 1000.0),
        ("A", "mA", 2.0, 2000.0),
        ("W", "kW", 500.0, 0.5),
        ("mW", "W", 250.0, 0.25),
        ("bar", "kPa", 1.0, 100.0),
        ("psi", "Pa", 1.0, 6894.757293168),
        ("lbf", "N", 1.0, 4.4482216152605),
        ("kN", "N", 1.0, 1000.0),
        ("GPa", "MPa", 1.0, 1000.0),
        ("ksi", "MPa", 1.0, 6.894757293168),
    ],
)
def test_known_unit_conversions(source, target, entered, expected):
    assert float(convert_stress(entered, source, target)) == pytest.approx(expected, rel=1e-12)
    assert float(convert_stress(expected, target, source)) == pytest.approx(entered, rel=1e-12)


def test_humidity_range_and_cross_type_conversion():
    for unit, bad in [("%RH", 101), ("RH fraction", 1.01), ("%RH", 0)]:
        with pytest.raises(ValueError):
            stress_values(bad, unit)
    assert float(stress_values(85, "%RH")) == 85
    assert float(stress_values(0.85, "RH fraction")) == 0.85
    with pytest.raises(ValueError, match="same stress type"):
        convert_stress(10, "V", "A")


def test_converted_electrical_fit_preserves_predictions_and_bounds():
    data = alt_example()
    data.Stress /= 10
    models = ["Weibull / Power", "Lognormal / Exponential"]
    volts = fit_alt(data, models, stress_unit="V")
    other = data.copy()
    other.Stress = convert_stress(data.Stress, "V", "mV")
    millivolts = fit_alt(other, models, stress_unit="mV")
    for name in models:
        np.testing.assert_allclose(
            volts.fits[name].quantile_bounds(np.repeat(5.0, 3), np.array([0.1, 0.5, 0.9]), 0.95),
            millivolts.fits[name].quantile_bounds(
                np.repeat(5000.0, 3), np.array([0.1, 0.5, 0.9]), 0.95
            ),
            rtol=2e-4,
        )
    assert np.allclose(volts.comparison.BIC, millivolts.comparison.BIC)
    assert np.allclose(
        millivolts.fits[models[0]].diagnostics["stress"],
        volts.fits[models[0]].diagnostics["stress"] * 1000,
    )
    chart = alt_chart(
        volts,
        models[0],
        data,
        {**ALT_SETTINGS, "stress_name": "Voltage", "stress_unit": "V"},
        {**ALT_VIEW, "use_stress": 5.0},
    )
    converted_chart = alt_chart(
        millivolts,
        models[0],
        other,
        {**ALT_SETTINGS, "stress_name": "Voltage", "stress_unit": "mV"},
        {**ALT_VIEW, "use_stress": 5000.0},
    )
    assert chart.layout.xaxis.title.text == "Voltage (V)"
    np.testing.assert_allclose(
        np.asarray(chart.layout.xaxis.range) * 1000, converted_chart.layout.xaxis.range
    )


def test_dual_humidity_conversion_labels_and_report():
    data = dual_example()
    result = fit_alt(data, ["Weibull / Power Exponential"], stress_unit2="%RH")
    other = data.copy()
    other.Stress2 = convert_stress(data.Stress2, "%RH", "RH fraction")
    fraction = fit_alt(other, ["Weibull / Power Exponential"], stress_unit2="RH fraction")
    model = result.fits["Weibull / Power Exponential"]
    np.testing.assert_allclose(
        model.quantile_bounds(np.tile([298.15, 50], (2, 1)), np.array([0.1, 0.5]), 0.95),
        fraction.fits[model.name].quantile_bounds(
            np.tile([298.15, 0.5], (2, 1)), np.array([0.1, 0.5]), 0.95
        ),
        rtol=2e-4,
    )
    chart = alt_chart(result, model.name, data, DUAL_SETTINGS, DUAL_VIEW)
    assert chart.layout.yaxis.title.text == "Humidity (%RH)"
    run = {
        "result": pack(result),
        "settings": DUAL_SETTINGS,
        "view": DUAL_VIEW,
        "data": frame_rows(data),
        "dataset_name": "Humidity test",
        "data_hash": "0123456789abcdef",
    }
    summary, _, tables, _notes = alt_report_sections(run)
    values = summary.set_index("Measure").Value
    assert values["Use stress 2 (entered / calculation)"] == "50 %RH / 50 %RH"
    assert values["Use stress (entered / calculation)"] == "25 °C / 298.15 K"
    assert "Humidity (%RH)" in dict(tables)["Stress-level summary"].columns


def test_unit_change_isolates_shared_data_and_preserves_missing_values():
    doc = new_project("shared", alt_example(), "alt")
    analysis = doc["analyses"][0]
    doc["analyses"].append(new_analysis(analysis["dataset_id"], "Other analysis", "alt"))
    doc["datasets"][0]["rows"][0]["Stress"] = None
    original = deepcopy(doc["datasets"][0])
    change_stress_unit(doc, analysis, "Temperature", "°F")
    assert doc["datasets"][0] == original
    assert analysis["dataset_id"] != doc["analyses"][1]["dataset_id"]
    assert doc["datasets"][1]["rows"][0]["Stress"] is None
    assert analysis["view"]["use_stress"] == pytest.approx(77)
    change_stress_unit(doc, analysis, "Voltage", "V")
    assert all(r["Stress"] is None for r in doc["datasets"][1]["rows"])
    assert analysis["settings"]["stress_name"] == "Voltage"
    assert analysis["view"]["use_stress"] == 0


def test_browser_unit_change_captures_pending_edit_and_survives_reopen():
    app = analysis_app(timeout=90)
    navigate(app, "alt")
    by_label(app.number_input, "Use stress (°C)").set_value(40).run()
    original = app.session_state.data.copy()
    revision = app.session_state.revision
    app.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"Stress": 90.0}},
        "added_rows": [],
        "deleted_rows": [],
    }
    by_label(app.selectbox, "Stress unit").set_value("°F").run()
    assert not app.exception and not app.error and not app.metric, [e.value for e in app.error]
    assert app.session_state.data.Stress.iloc[0] == pytest.approx(194)
    np.testing.assert_allclose(
        app.session_state.data.Stress.iloc[1:], original.Stress.iloc[1:] * 1.8 + 32
    )
    assert app.session_state.p_use_stress == pytest.approx(104)
    by_label(app.button, "Run ALT analysis →").click().run()
    assert not app.exception and not app.error and len(app.metric) == 4
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert by_label(reopened.selectbox, "Stress type").value == "Temperature"
    assert by_label(reopened.selectbox, "Stress unit").value == "°F"
    assert by_label(reopened.number_input, "Use stress (°F)").value == pytest.approx(104)


def test_browser_new_type_custom_labels_and_dual_units():
    app = analysis_app(timeout=90)
    navigate(app, "alt")
    by_label(app.selectbox, "Stress type").set_value("Voltage").run()
    assert not app.exception
    assert app.session_state.data.Stress.isna().all()
    assert by_label(app.selectbox, "Stress unit").options == ["V", "mV", "kV"]
    by_label(app.text_area, "ALT table").set_value(
        "Time,Status,Stress\n10,Failed,12\n20,Failed,12\n30,Failed,8\n40,Censored,8\n50,Failed,8"
    )
    by_label(app.button, "Use pasted ALT data").click().run()
    by_label(app.button, "Run ALT analysis →").click().run()
    by_label(app.number_input, "Use stress (V)").set_value(5).run()
    assert not app.exception and not app.error
    by_label(app.selectbox, "Stress unit").set_value("mV").run()
    assert app.session_state.p_use_stress == 5000
    assert app.session_state.data.Stress.tolist() == [12000, 12000, 8000, 8000, 8000]
    by_label(app.selectbox, "Number of stresses").set_value(2).run()
    by_label(app.selectbox, "Stress 2 unit").set_value("RH fraction").run()
    assert not app.exception
    assert by_label(app.selectbox, "Stress 1 unit").value == "mV"
    assert app.session_state.p_use_stress2 == 0.5
    by_label(app.selectbox, "Stress 1 type").set_value("Custom").run()
    by_label(app.text_input, "Stress 1 custom unit").set_value("widgets/min").run()
    doc, _, _ = ProjectStore(app.session_state.project_path).load()
    current = next(a for a in doc["analyses"] if a["id"] == doc["active_analysis"])
    assert stress_label(current["settings"]) == "Stress (widgets/min)"


def test_legacy_custom_and_temperature_projects_keep_saved_fingerprints():
    old = {k: v for k, v in ALT_SETTINGS.items() if k not in {"stress_type", "stress_custom_unit"}}
    assert fingerprint(frame_rows(alt_example()), old) == fingerprint(
        frame_rows(alt_example()), ALT_SETTINGS
    )
    doc = new_project("Legacy", dual_example(), "alt_dual")
    settings = doc["analyses"][0]["settings"]
    settings.pop("stress_type2")
    settings.pop("stress_custom_unit2")
    settings.update(stress_unit2="Other (positive)", stress_name2="Humidity (% RH)")
    ProjectStore(project_root() / doc["id"]).save(doc, 0)
    app = analysis_app(timeout=90)
    assert not app.exception and not app.error
    assert by_label(app.selectbox, "Stress 2 type").value == "Custom"
    assert app.session_state.data.Stress2.tolist() == dual_example().Stress2.tolist()
