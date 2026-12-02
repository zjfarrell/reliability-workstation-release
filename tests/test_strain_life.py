import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import (
    analysis_app,
    by_label,
    navigate,
    project_page,
)

from projects import (
    ProjectStore,
    change_physics_mode,
    import_project_archive,
    new_project,
    now,
    workspace_group,
)
from reports import build_report
from snapshots import pack, unpack
from strain_life import (
    METHODS,
    SETTINGS,
    VIEW,
    calculate,
    chart,
    components,
    equation_terms,
    properties,
    solve_life,
    strain_components,
    stress_from_strain,
)


def test_amplitude_inverse_and_elastic_plastic_balance():
    s = deepcopy(SETTINGS)
    s["compare_enabled"] = True
    r = calculate(s)
    for d in r.designs:
        assert d["strain"] == pytest.approx(0.005)
        assert d["elastic_strain"] + d["plastic_strain"] == pytest.approx(0.005)
        a, b = components(d["terms"], d["life"])
        assert a + b == pytest.approx(0.005, rel=1e-11)
        assert d["maximum"] - d["minimum"] == pytest.approx(2 * d["stress"])
    assert r.designs[1]["life"] > r.designs[0]["life"]
    for n in [0.05, 0.2, 0.5]:
        p = properties(s, "a")
        p["n"] = n
        for strain in [1e-8, 0.001, 0.05]:
            stress = stress_from_strain(strain, p)
            assert sum(strain_components(stress, p)) == pytest.approx(strain, rel=1e-9)


def test_uncorrected_life_matches_upstream_and_stress_input():
    from reliability.PoF import strain_life_diagram

    r = calculate(deepcopy(SETTINGS))
    d = r.designs[0]
    native = strain_life_diagram(
        **d["properties"], max_stress=d["stress"], show_plot=False, print_results=False
    )
    assert d["life"] == pytest.approx(native.cycles_to_failure, rel=1e-8)
    s = deepcopy(SETTINGS)
    s.update(input_mode="Stress amplitude", stress_amplitude=d["stress"])
    assert calculate(s).designs[0]["life"] == pytest.approx(d["life"], rel=1e-10)


@pytest.mark.parametrize(
    "method,native_method",
    [("Morrow", "morrow"), ("Modified Morrow", "modified_morrow"), ("SWT", "SWT")],
)
def test_correction_equations_match_upstream_for_fixed_extrema(method, native_method):
    from reliability.PoF import strain_life_diagram

    p = properties(SETTINGS, "a")
    maximum = 500.0
    minimum = 100.0
    mean = 300.0
    strain = (sum(strain_components(maximum, p)) - sum(strain_components(minimum, p))) / 2
    terms, effective = equation_terms(p, method, mean, maximum)
    native = strain_life_diagram(
        **p,
        max_stress=maximum,
        min_stress=minimum,
        mean_stress_correction_method=native_method,
        show_plot=False,
        print_results=False,
    )
    assert solve_life(terms, strain) == pytest.approx(native.cycles_to_failure, rel=1e-7)
    assert effective == method


@pytest.mark.parametrize("method", METHODS)
def test_mean_stress_correction_residuals_and_zero_mean_convention(method):
    s = deepcopy(SETTINGS)
    baseline = calculate(s).designs[0]["life"]
    s["correction"] = method
    assert calculate(s).designs[0]["life"] == pytest.approx(baseline)
    s["strain_mean_stress"] = 100.0
    d = calculate(s).designs[0]
    p = d["properties"]
    rev = 2 * d["life"]
    if method == "SWT":
        rhs = (p["sigma_f"] ** 2 / p["E"]) * rev ** (2 * p["b"]) + p["sigma_f"] * p[
            "epsilon_f"
        ] * rev ** (p["b"] + p["c"])
        assert d["maximum"] * d["strain"] == pytest.approx(rhs, rel=1e-10)
    else:
        reduction = 1 if method == "None" else (p["sigma_f"] - 100) / p["sigma_f"]
        rhs = (p["sigma_f"] / p["E"]) * reduction * rev ** p["b"] + p["epsilon_f"] * (
            reduction ** (p["c"] / p["b"]) if method == "Modified Morrow" else 1
        ) * rev ** p["c"]
        assert d["strain"] == pytest.approx(rhs, rel=1e-10)
    if method != "None":
        assert d["life"] < baseline


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"a_E": 0}, "range"),
        ({"a_b": 0}, "range"),
        ({"a_n": -1}, "range"),
        ({"strain_percent": 0}, "range"),
        ({"strain_percent": float("nan")}, "range"),
        ({"correction": "Morrow", "strain_mean_stress": 1000}, "below"),
        ({"correction": "SWT", "strain_mean_stress": -10000}, "positive maximum"),
        ({"strain_percent": 100.0, "a_epsilon_f": 0.0001}, "below 0.5"),
        ({"strain_percent": 1e-7}, "exceeds 1e15"),
    ],
)
def test_invalid_and_unresolved_inputs(changes, match):
    s = deepcopy(SETTINGS)
    s.update(changes)
    with pytest.raises(ValueError, match=match):
        calculate(s)


def test_units_scale_stresses_not_life_and_plot_modes():
    s = deepcopy(SETTINGS)
    s.update(correction="SWT", strain_mean_stress=100.0, compare_enabled=True)
    r = calculate(s)
    s["unit"] = "GPa"
    s["strain_mean_stress"] /= 1000
    for prefix in ["a", "b"]:
        for key in ["E", "sigma_f", "K"]:
            s[prefix + "_" + key] /= 1000
    scaled = calculate(s)
    for a, b in zip(r.designs, scaled.designs, strict=False):
        assert a["life"] == pytest.approx(b["life"], rel=1e-10)
    f = chart(r)
    assert any("SWT mixed term" in (tr.name or "") for tr in f.data)
    assert len(chart(r, show_components=False).data) == 4
    assert (
        len(chart(r, show_comparison=False, selected="Design B", show_components=False).data) == 2
    )
    f = chart(r, plot_view="Cyclic stress–strain")
    assert f.layout.xaxis.title.text == "Cyclic strain amplitude (%)"
    assert all(np.isfinite(np.asarray(tr.x)).all() for tr in f.data)


def test_mode_round_trip_keeps_s_n_data_and_results():
    doc = new_project("Fatigue", pd.DataFrame(columns=["Time", "Status"]), "physics")
    a = doc["analyses"][0]
    a["settings"]["a_rows"][0]["Stress"] = 355.0
    a["last_run_id"] = "stress-life-run"
    old = deepcopy(a)
    change_physics_mode(doc, a, "physics_strain")
    assert workspace_group(a["workspace"]) == "physics" and a["last_run_id"] is None
    a["settings"]["a_E"] = 190000.0
    a["last_run_id"] = "strain-life-run"
    change_physics_mode(doc, a, "physics")
    assert a["settings"] == old["settings"] and a["last_run_id"] == "stress-life-run"
    change_physics_mode(doc, a, "physics_strain")
    assert a["settings"]["a_E"] == 190000.0 and a["last_run_id"] == "strain-life-run"
    assert len(doc["datasets"]) == 2


def test_report_snapshot_and_export_no_recalculation(monkeypatch):
    s = deepcopy(SETTINGS)
    s.update(compare_enabled=True, correction="SWT", strain_mean_stress=100.0)
    result = calculate(s)
    payload = json.loads(json.dumps(pack(result), allow_nan=False))
    restored = unpack(payload)
    assert restored.designs == result.designs
    monkeypatch.setattr(
        "strain_life.calculate", lambda *a: pytest.fail("Do not recalculate saved results")
    )
    run = {
        "id": "strain-life-test",
        "created_at": now(),
        "analysis_name": "Strain-life comparison",
        "dataset_name": "Material specification",
        "settings": s,
        "view": VIEW,
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    html, pdf = build_report("Fatigue", [run], include_data=True)
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    for expected in ["Design A", "Design B", "Material properties", "SWT", "reversals"]:
        assert expected in text
    assert "source data" not in text.lower()
    assert b"Strain-life comparison" in html


def test_ui_mode_switch_edit_compare_restore_saved_run_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    sn_rows = deepcopy(app.session_state.p_b_rows)
    by_label(app.selectbox, "Analysis type").set_value("physics_strain").run()
    assert not app.exception and not app.error and len(app.metric) == 3
    assert by_label(app.selectbox, "Workspace").options == ["Life data", "Physics of Failure"]
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    by_label(app.number_input, "Elastic modulus E").set_value(180000.0).run()
    by_label(app.number_input, "Mean stress").set_value(100.0).run()
    by_label(app.selectbox, "Mean-stress correction").set_value("SWT").run()
    by_label(app.selectbox, "Chart").set_value("Cyclic stress–strain").run()
    by_label(app.selectbox, "Displayed design").set_value("Design A").run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    assert by_label(app.number_input, "Elastic modulus E").value == 180000.0
    for widget in app.number_input:
        assert widget.proto.set_value
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    a = doc["analyses"][-1]
    run_id = a["last_run_id"]
    assert a["workspace"] == "physics_strain"
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == store.get_run(run_id)
    by_label(app.selectbox, "Analysis type").set_value("physics").run()
    assert app.session_state.p_b_rows == sn_rows and not app.exception
    # Restore strain-life inputs from the shared immutable history while in S-N mode.
    project_page(app, "Reports")
    by_label(app.selectbox, "Completed run").set_value(run_id).run()
    by_label(app.button, "Restore run inputs").click().run()
    assert by_label(app.selectbox, "Analysis type").value == "physics_strain"
    assert by_label(app.number_input, "Elastic modulus E").value == 180000.0
    navigate(app, "stress_strength")
    navigate(app, "physics")
    assert by_label(app.selectbox, "Analysis type").value == "physics_strain"
    by_label(app.number_input, "Mean stress").set_value(-10000.0).run()
    assert app.error and not app.metric and not app.exception
    by_label(app.number_input, "Mean stress").set_value(100.0).run()
    monkeypatch.setattr(
        "strain_life_ui.calculate", lambda *a: pytest.fail("Reopen must use saved snapshot")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and len(reopened.metric) == 3
