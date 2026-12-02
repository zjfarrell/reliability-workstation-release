import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, navigate

from fatigue import (
    MODELS,
    SETTINGS,
    VIEW,
    calculate,
    chart,
    fit_curve,
    life_at,
    read_csv,
    stress_at,
)
from projects import ProjectStore, import_project_archive, now
from reports import build_report
from snapshots import pack, unpack


def specified(**changes):
    s = deepcopy(SETTINGS)
    s.update(
        a_source="Specified curve",
        a_reference_stress=100.0,
        a_reference_cycles=10000.0,
        a_basquin_slope=-0.5,
        query_stress=200.0,
        query_cycles=40000.0,
        spectrum=[{"Stress": 200.0, "Cycles": 250.0}, {"Stress": 100.0, "Cycles": 1000.0}],
        **changes,
    )
    return s


def test_basquin_inverse_miner_closed_form_and_design_load_scaling():
    s = specified(
        compare_enabled=True,
        b_source="Specified curve",
        b_reference_stress=100.0,
        b_reference_cycles=10000.0,
        b_basquin_slope=-0.5,
        b_load_factor=0.5,
    )
    r = calculate(s)
    a, b = r.curves
    assert a["query_life"] == pytest.approx(2500.0)
    assert a["target_stress"] == pytest.approx(50.0)
    assert a["damage"] == pytest.approx(0.2)
    assert a["repetitions"] == pytest.approx(5.0)
    assert a["total_cycles"] == pytest.approx(6250.0)
    assert b["damage"] == pytest.approx(0.05)
    assert b["query_life"] == pytest.approx(10000.0)
    assert life_at(a, float(stress_at(a, 12345.0))) == pytest.approx(12345.0)


def test_semilog_matches_library_curve_and_miner_example(capsys):
    import matplotlib.pyplot as plt
    from reliability.PoF import SN_diagram, palmgren_miner_linear_damage

    s = deepcopy(SETTINGS)
    s["a_model"] = MODELS[1]
    c = fit_curve(s, "a")
    data = pd.DataFrame(s["a_rows"])
    data = data[data.Status == "Failure"]
    fig = plt.figure()
    SN_diagram(
        stress=data.Stress.tolist(),
        cycles=data.Cycles.tolist(),
        method_for_bounds=None,
        show_endurance_limit=False,
    )
    x, y = plt.gca().lines[0].get_data()
    mask = y > 0
    np.testing.assert_allclose(stress_at(c, x[mask]), y[mask], rtol=1e-12)
    plt.close(fig)
    palmgren_miner_linear_damage([50000, 6500, 1000], [40 / 60, 15 / 60, 5 / 60], [1, 2, 4])
    output = capsys.readouterr().out
    expected = 1 / sum(np.array([40 / 60, 15 / 60, 5 / 60]) / np.array([50000, 6500, 1000]))
    assert str(round(expected, 5)) in output


def test_known_basquin_fit_runouts_excluded_and_points_shown():
    s = deepcopy(SETTINGS)
    n = np.array([100.0, 1000.0, 10000.0, 100000.0])
    stress = 1000 * n ** (-0.2)
    s["a_rows"] = [
        {"Cycles": float(x), "Stress": float(y), "Status": "Failure"}
        for x, y in zip(n, stress, strict=False)
    ]
    s["a_rows"].append({"Cycles": 1e7, "Stress": 50.0, "Status": "Runout"})
    c = fit_curve(s, "a")
    assert c["slope"] == pytest.approx(-0.2)
    assert life_at(c, 100.0) == pytest.approx(1e5)
    r = calculate(s)
    f = chart(r)
    assert any("Runout" in tr.name for tr in f.data if tr.name)
    assert not any("Runout" in (tr.name or "") for tr in chart(r, show_points=False).data)
    assert not any("CI" in (tr.name or "") for tr in chart(r, show_ci=False).data)
    assert any("excluded" in n for n in r.notices)


def test_confidence_band_matches_regression_formula():
    from scipy.stats import t

    s = deepcopy(SETTINGS)
    r = calculate(s)
    c = r.curves[0]
    reg = c["regression"]
    fig = chart(r)
    x = np.asarray(fig.data[0].x)
    lo = np.asarray(fig.data[0].y)
    hi = np.asarray(fig.data[1].y)
    width = t.ppf(0.975, reg["n"] - 2) * np.sqrt(
        reg["variance"] * (1 / reg["n"] + (np.log10(x) - c["centre"]) ** 2 / reg["ss"])
    )
    np.testing.assert_allclose(np.log10(hi) - np.log10(lo), 2 * width)


def test_both_designs_default_to_fitted_data_with_points_and_confidence_bands():
    s = deepcopy(SETTINGS)
    s["compare_enabled"] = True
    assert s["a_source"] == s["b_source"] == "Test data"
    # Separate test observations demonstrate each band's own fit and scatter.
    s["b_rows"] = deepcopy(s["a_rows"])
    for row in s["b_rows"]:
        row["Stress"] *= 1.1
    result = calculate(s)
    fig = chart(result)
    for label in ["Design A", "Design B"]:
        points = next(tr for tr in fig.data if tr.name == label + " · Failure")
        assert len(points.x) == 12
        band = next(
            tr for tr in fig.data if (tr.name or "").startswith(label) and "mean CI" in tr.name
        )
        assert band.fill == "tonexty" and len(band.x) > 0
    upper_a = next(
        tr for tr in fig.data if (tr.name or "").startswith("Design A") and "mean CI" in tr.name
    )
    upper_b = next(
        tr for tr in fig.data if (tr.name or "").startswith("Design B") and "mean CI" in tr.name
    )
    np.testing.assert_allclose(upper_b.y, 1.1 * np.asarray(upper_a.y))
    assert not any("mean CI" in (tr.name or "") for tr in chart(result, show_ci=False).data)
    assert not any(tr.mode == "markers" for tr in chart(result, show_points=False).data)


def test_design_examples_are_distinct_and_b_has_longer_life():
    s = deepcopy(SETTINGS)
    s["compare_enabled"] = True
    assert s["a_rows"] != s["b_rows"]
    result = calculate(s)
    a, b = result.curves
    assert b["query_life"] > a["query_life"]
    assert b["damage"] < a["damage"]
    assert b["regression"]["variance"] > 0


def test_endurance_limit_zero_damage_and_conflicting_failures():
    s = specified(a_limit_enabled=True, a_endurance_limit=90.0)
    s["query_stress"] = 80.0
    s["spectrum"] = [{"Stress": 80.0, "Cycles": 1000.0}]
    r = calculate(s)
    c = r.curves[0]
    assert c["query_life"] is None and c["repetitions"] is None and c["damage"] == 0
    assert r.damage["Life N"].isna().all()
    assert "No modeled" in r.comparison.iloc[0]["Life at query (cycles)"]
    json.dumps(pack(r), allow_nan=False)
    s = deepcopy(SETTINGS)
    s.update(a_limit_enabled=True, a_endurance_limit=220.0)
    with pytest.raises(ValueError, match="conflicts"):
        calculate(s)


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"a_rows": []}, "three failures"),
        ({"a_rows": [{"Stress": 100.0, "Cycles": 100.0, "Status": "Failure"}] * 3}, "distinct"),
        ({"a_source": "Specified curve", "a_basquin_slope": 0.0}, "negative"),
        ({"spectrum": []}, "spectrum"),
        ({"spectrum": [{"Stress": -1.0, "Cycles": 100.0}]}, "positive"),
        ({"query_stress": float("nan")}, "finite"),
        ({"confidence": 100}, "Confidence"),
        ({"stress_ratio": 1.0}, "ratio"),
        ({"a_rows": [{"Stress": 100.0, "Cycles": None, "Status": "Failure"}]}, "positive"),
    ],
)
def test_invalid_inputs(changes, match):
    s = deepcopy(SETTINGS)
    s.update(changes)
    with pytest.raises(ValueError, match=match):
        calculate(s)


def test_import_and_unit_scaling():
    f = read_csv("Stress\tCycles\tStatus\n200\t10000\tFailure\n100\t20000\tRunout")
    assert f.Status.tolist() == ["Failure", "Runout"]
    with pytest.raises(ValueError, match="Required"):
        read_csv("a,b\n1,2")
    s = deepcopy(SETTINGS)
    r = calculate(s)
    s["unit"] = "GPa"
    s["query_stress"] /= 1000
    for row in s["a_rows"] + s["spectrum"]:
        row["Stress"] /= 1000
    scaled = calculate(s)
    assert scaled.curves[0]["damage"] == pytest.approx(r.curves[0]["damage"])
    assert scaled.curves[0]["query_life"] == pytest.approx(r.curves[0]["query_life"])


def test_snapshots_reports_no_recalculation_and_portable_json(monkeypatch):
    s = specified(compare_enabled=True)
    r = calculate(s)
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    monkeypatch.setattr("fatigue.calculate", lambda *a: pytest.fail("Must not refit"))
    restored = unpack(payload)
    assert restored.curves == r.curves
    run = {
        "id": "fatigue-test",
        "created_at": now(),
        "analysis_name": "Fatigue design",
        "dataset_name": "Fatigue specification",
        "settings": s,
        "view": VIEW,
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    html, pdf = build_report("Fatigue", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for expected in ["Design A", "Design B", "Curve parameters", "Load-spectrum damage", "Miner"]:
        assert expected in text
    assert b"Fatigue design" in html


def test_ui_imports_comparison_switches_persistence_invalid_draft_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    assert not app.exception and not app.error and len(app.metric) == 3
    by_label(app.text_area, "Paste fatigue tests").set_value(
        "Stress,Cycles,Status\n300,10000,Failure\n250,100000,Failure\n200,1000000,Failure\n150,2000000,Runout"
    )
    by_label(app.button, "Use fatigue tests").click().run()
    assert not app.error and len(app.session_state.p_a_rows) == 4
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    assert by_label(app.selectbox, "Curve source").value == "Test data"
    assert app.session_state.result.curves[1]["regression"] is not None
    by_label(app.button, "Load example").click().run()
    assert app.session_state.p_b_rows == SETTINGS["b_rows"]
    assert app.session_state.p_a_rows[0]["Stress"] == 300.0
    by_label(app.selectbox, "Curve source").set_value("Specified curve").run()
    by_label(app.number_input, "Reference stress amplitude").set_value(280.0).run()
    by_label(app.number_input, "Load multiplier").set_value(0.9).run()
    by_label(app.selectbox, "Displayed design").set_value("Design A").run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    assert not app.exception and not app.error
    assert by_label(app.number_input, "Reference stress amplitude").value == 280.0
    assert by_label(app.number_input, "Load multiplier").value == 0.9
    for control in app.number_input:
        assert control.proto.set_value
    by_label(app.selectbox, "Chart").set_value("Damage by block").run()
    by_label(app.text_area, "Paste load spectrum").set_value("Stress,Cycles\n200,1000\n250,2000")
    by_label(app.button, "Use load spectrum").click().run()
    assert not app.error and len(app.session_state.p_spectrum) == 2
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    a = doc["analyses"][-1]
    assert a["workspace"] == "physics" and a["settings"]["b_reference_stress"] == 280.0
    run = store.get_run(a["last_run_id"])
    assert run["view"]["plot_view"] == "Damage by block"
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run["id"]) == run
    navigate(app, "stress_strength")
    navigate(app, "physics")
    assert not app.exception and not app.error and app.session_state.p_a_rows[0]["Stress"] == 300.0
    by_label(app.button, "Clear table").click().run()
    # Currently displayed B uses a specified curve: empty retained test data is valid.
    assert not app.error
    by_label(app.selectbox, "Curve source").set_value("Test data").run()
    assert app.error and not app.metric
    assert store.load()[0]["analyses"][-2]["settings"]["b_rows"] == []
    by_label(app.selectbox, "Curve source").set_value("Specified curve").run()
    monkeypatch.setattr(
        "fatigue_ui.calculate",
        lambda *a: pytest.fail("Saved fatigue result must reopen without refitting"),
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and len(reopened.metric) == 3
