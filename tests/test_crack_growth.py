import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.integrate import quad
from test_app import (
    analysis_app,
    by_label,
    navigate,
    project_page,
)

from crack_growth import (
    SETTINGS,
    VIEW,
    calculate,
    chart,
    cycles_between,
    history_frame,
    intensity,
    properties,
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


def settings(**changes):
    s = deepcopy(SETTINGS)
    s.update(changes)
    return s


@pytest.mark.parametrize("geometry", ["Edge", "Centre"])
def test_updated_and_simplified_match_native(geometry):
    from reliability.PoF import fracture_mechanics_crack_growth

    s = settings(a_geometry=geometry, a_load=103.0, a_C=3.81e-12)
    d = calculate(s).designs[0]
    # Kt has no physical effect when D=0; 2 avoids upstream edge 0/0 at Kt=1.
    native = fracture_mechanics_crack_growth(
        Kc=66.0,
        C=3.81e-12,
        m=3.0,
        P=0.103,
        W=100.0,
        t=5.0,
        Kt=2.0,
        a_initial=1.0,
        crack_type="edge" if geometry == "Edge" else "center",
        print_results=False,
        show_plot=False,
    )
    assert d["updated"]["life"] == pytest.approx(native.Nf_total_iterative, abs=12)
    assert d["updated"]["critical"] == pytest.approx(native.final_crack_length_iterative, rel=1e-3)
    assert d["simplified"]["life"] == pytest.approx(native.Nf_total_simplified, rel=1e-10)
    assert d["simplified"]["critical"] == pytest.approx(
        native.final_crack_length_simplified, rel=1e-10
    )


@pytest.mark.parametrize("m", [0.5, 2.0, 2.000001, 3.0, 5.0])
def test_integration_against_closed_form_and_independent_quad(m):
    p = properties(settings(a_m=m), "a")
    a, b = 1.0, 10.0
    f = 1.12
    stress = 1000 * p["load"] / (p["width"] * p["thickness"])
    exponent = 1 - m / 2
    numerator = (
        np.log(b / a) if m == 2 else ((b / 1000) ** exponent - (a / 1000) ** exponent) / exponent
    )
    expected = numerator / (p["C"] * (f * stress * np.sqrt(np.pi)) ** m)
    assert float(cycles_between(a, b, p, True)) == pytest.approx(expected, rel=1e-9)
    independent = quad(
        lambda x: 1 / (1000 * p["C"] * float(intensity(x, p)) ** m),
        a,
        b,
        epsabs=1e-10,
        epsrel=1e-11,
    )[0]
    assert float(cycles_between(a, b, p)) == pytest.approx(independent, rel=1e-9)


def test_target_fracture_boundary_and_already_critical():
    d = calculate(settings(endpoint="Target crack size", a_target=5.0)).designs[0]["updated"]
    assert d["status"] == "Target reached" and d["end"] == 5.0 and d["life"] < d["fracture_life"]
    assert d["lengths"][-1] == 5.0 and d["cycles"][-1] == d["life"]
    r = calculate(settings(endpoint="Target crack size", a_target=30.0))
    d = r.designs[0]["updated"]
    assert d["status"] == "Fracture" and d["end"] == d["critical"] < 30.0
    assert any("before the requested" in n for n in r.notices)
    r = calculate(settings(a_load=1.0))
    d = r.designs[0]["updated"]
    assert (
        d["status"] == "Geometry limit"
        and d["critical"] is None
        and d["fracture_life"] is None
        and d["end"] == 50.0
    )
    r = calculate(settings(a_load=1000.0))
    d = r.designs[0]["updated"]
    assert d["status"] == "Already critical" and d["life"] == d["fracture_life"] == 0.0
    assert d["critical"] < 1.0 and d["end"] == 1.0
    assert d["cycles"] == [0.0] and any("already" in n for n in r.notices)
    assert all(np.isfinite(chart(r).layout.yaxis.range))


def test_C_scaling_and_monotonic_growth_and_units():
    a = calculate(settings()).designs[0]
    b = calculate(settings(a_C=SETTINGS["a_C"] * 2)).designs[0]
    assert a["updated"]["life"] == pytest.approx(2 * b["updated"]["life"])
    assert a["updated"]["critical"] == b["updated"]["critical"]
    for mode in ["updated", "simplified"]:
        r = a[mode]
        assert np.all(np.diff(r["lengths"]) > 0) and np.all(np.diff(r["cycles"]) > 0)
        assert r["intensity"][-1] == pytest.approx(66.0)
        assert r["rate"][0] == pytest.approx(1000 * SETTINGS["a_C"] * r["intensity"][0] ** 3)
    p = a["properties"]
    # 100 kN / 500 mm2 = 200 MPa in the constant-geometry formula.
    assert float(intensity(1.0, p, True)) == pytest.approx(1.12 * 200 * np.sqrt(np.pi * 0.001))


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"a_load": 0}, "range"),
        ({"a_C": float("nan")}, "range"),
        ({"a_m": 0}, "range"),
        ({"a_initial": 50.0}, "below half"),
        ({"endpoint": "Target crack size", "a_target": 0.5}, "must exceed"),
        ({"endpoint": "Target crack size", "a_target": 60.0}, "half the plate"),
        ({"a_geometry": "Hole"}, "geometry"),
        ({"endpoint": "Unknown"}, "Choose"),
        ({"a_C": 1e-30}, "1e15"),
    ],
)
def test_invalid_inputs(changes, match):
    with pytest.raises(ValueError, match=match):
        calculate(settings(**changes))


def test_comparisons_charts_export_and_snapshot_reports(monkeypatch):
    s = settings(compare_enabled=True, endpoint="Target crack size", a_target=5.0, b_target=6.0)
    r = calculate(s)
    assert r.designs[0]["updated"]["life"] != r.designs[1]["updated"]["life"]
    frame = history_frame(r)
    assert set(frame["Design"]) == {"Design A", "Design B"}
    assert set(frame.Method) == {"Updated geometry", "Simplified"}
    for mode in [
        "Crack size vs cycles",
        "Stress intensity vs crack size",
        "Growth rate vs crack size",
    ]:
        f = chart(r, plot_view=mode, show_simplified=True)
        assert all(
            np.isfinite(np.asarray(tr.x)).all() and np.isfinite(np.asarray(tr.y)).all()
            for tr in f.data
        )
        only = chart(r, plot_view=mode, selected="Design B", show_comparison=False)
        assert all("Design B" in tr.name for tr in only.data)
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    assert unpack(payload).designs == r.designs
    monkeypatch.setattr(
        "crack_growth.calculate", lambda *a: pytest.fail("Do not recalculate snapshots")
    )
    run = {
        "id": "crack-test",
        "created_at": now(),
        "analysis_name": "Crack-growth comparison",
        "dataset_name": "Plate specification",
        "settings": s,
        "view": {**VIEW, "show_simplified": True},
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    html, pdf = build_report("Fatigue", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for expected in [
        "Design A",
        "Design B",
        "Target reached",
        "Paris",
        "Geometry, load and material",
    ]:
        assert expected in text
    assert "source data" not in text.lower() and b"Crack-growth comparison" in html


def test_all_three_modes_keep_inputs_and_run_ids():
    doc = new_project("Fatigue", pd.DataFrame(columns=["Time", "Status"]), "physics")
    a = doc["analyses"][0]
    a["settings"]["a_rows"][0]["Stress"] = 355.0
    a["last_run_id"] = "sn"
    old = deepcopy(a["settings"])
    change_physics_mode(doc, a, "physics_strain")
    a["settings"]["a_E"] = 180000.0
    a["last_run_id"] = "strain"
    change_physics_mode(doc, a, "physics_crack")
    a["settings"]["a_load"] = 123.0
    a["last_run_id"] = "crack"
    assert workspace_group(a["workspace"]) == "physics"
    change_physics_mode(doc, a, "physics")
    assert a["settings"] == old and a["last_run_id"] == "sn"
    change_physics_mode(doc, a, "physics_strain")
    assert a["settings"]["a_E"] == 180000.0 and a["last_run_id"] == "strain"
    change_physics_mode(doc, a, "physics_crack")
    assert a["settings"]["a_load"] == 123.0 and a["last_run_id"] == "crack"
    assert len(doc["datasets"]) == 3


def test_ui_compare_switch_restore_reopen_and_error(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "physics")
    rows = deepcopy(app.session_state.p_b_rows)
    by_label(app.selectbox, "Analysis type").set_value("physics_crack").run()
    assert not app.exception and not app.error and len(app.metric) == 3
    assert by_label(app.selectbox, "Workspace").options == ["Life data", "Physics of Failure"]
    by_label(app.checkbox, "Compare another design").check().run()
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    by_label(app.number_input, "Maximum load (kN)").set_value(85.0).run()
    by_label(app.selectbox, "Crack geometry").set_value("Centre").run()
    by_label(app.selectbox, "Predict to").set_value("Target crack size").run()
    by_label(app.number_input, "Target crack a (mm)").set_value(6.0).run()
    by_label(app.checkbox, "Show simplified model").check().run()
    by_label(app.selectbox, "Chart").set_value("Stress intensity vs crack size").run()
    by_label(app.selectbox, "Displayed design").set_value("Design A").run()
    assert by_label(app.number_input, "Maximum load (kN)").value == 100.0
    by_label(app.selectbox, "Displayed design").set_value("Design B").run()
    assert by_label(app.number_input, "Maximum load (kN)").value == 85.0
    assert by_label(app.selectbox, "Crack geometry").value == "Centre"
    for widget in app.number_input:
        assert widget.proto.set_value
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    a = doc["analyses"][-1]
    run_id = a["last_run_id"]
    assert a["workspace"] == "physics_crack"
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == store.get_run(run_id)
    by_label(app.selectbox, "Analysis type").set_value("physics_strain").run()
    by_label(app.selectbox, "Analysis type").set_value("physics").run()
    assert app.session_state.p_b_rows == rows
    project_page(app, "Reports")
    by_label(app.selectbox, "Completed run").set_value(run_id).run()
    by_label(app.button, "Restore run inputs").click().run()
    assert by_label(app.selectbox, "Analysis type").value == "physics_crack"
    assert by_label(app.number_input, "Maximum load (kN)").value == 85.0
    by_label(app.number_input, "Initial crack a (mm)").set_value(60.0).run()
    assert app.error and not app.metric and not app.exception
    by_label(app.number_input, "Initial crack a (mm)").set_value(0.75).run()
    assert not app.error and not app.exception
    monkeypatch.setattr(
        "crack_growth_ui.calculate", lambda *a: pytest.fail("Reopen must use snapshot")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and len(reopened.metric) == 3
