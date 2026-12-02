import io
import itertools
from copy import deepcopy

import numpy as np
import pytest
from pypdf import PdfReader
from streamlit.testing.v1 import AppTest
from test_app import APP, analysis_app, by_label, navigate

import system_reliability as s
from parts import models_for
from projects import ProjectStore, import_project_archive


@pytest.mark.parametrize("k", [1, 2, 3])
def test_unequal_threshold_matches_independent_enumeration_and_density(k):
    rates = np.array([0.01, 0.03, 0.07])
    t = 12.0

    def exact(t):
        r = np.exp(-rates * t)
        return sum(
            np.prod([r[i] if b else 1 - r[i] for i, b in enumerate(bits)])
            for bits in itertools.product([0, 1], repeat=3)
            if sum(bits) >= k
        )

    r = np.exp(-rates * t)
    actual, density = s.probability(list(zip(r, rates * r, strict=False)), k)
    assert actual == pytest.approx(exact(t))
    assert density == pytest.approx(-(exact(t + 1e-4) - exact(t - 1e-4)) / 2e-4, rel=1e-7)


def test_logic_conversion_and_repeated_identity_rejection():
    leaf = {"id": "one", "kind": "part", "name": "Motor", "source": {}}
    group = {
        "id": "root",
        "name": "System",
        "kind": "koon",
        "k": 2,
        "children": [leaf, {**leaf, "id": "two"}, {**leaf, "id": "three"}],
    }
    assert s.gate(group, True) == "2 of 3 fail"
    group["k"] = 1
    assert s.gate(group, True) == "3 of 3 fail"
    group["children"].append(leaf)
    with pytest.raises(ValueError, match="unique identity"):
        s.validate(group, False)
    group["children"].pop()
    group["k"] = 5
    with pytest.raises(ValueError, match="K must"):
        s.validate(group)


def prepared_app():
    app = analysis_app(timeout=60)
    by_label(app.button, "Parts").click().run()
    from test_parts_table import select_part

    select_part(app, app.session_state.project_doc["parts"][0]["id"])
    by_label(app.text_input, "Name").set_value("Bearing")
    by_label(app.text_input, "Number").set_value("BRG-01")
    by_label(app.text_input, "Revision").set_value("A")
    by_label(app.button, "Save part details").click().run()
    assert not app.exception
    choice = by_label(app.selectbox, "Saved model")
    values = models_for(
        app.session_state.project_doc,
        app.session_state.project_doc["parts"][0],
        ProjectStore(app.session_state.project_path).runs(),
    )
    choice.set_value(next(k for k in values if k.endswith(" / Weibull"))).run()
    by_label(app.button, "Use as part model").click().run()
    navigate(app, "system")
    assert not app.exception
    return app


def test_parts_system_diagrams_calculate_save_reopen_and_report(monkeypatch):
    app = prepared_app()
    for _ in range(3):
        by_label(app.button, "Add instance").click().run()
    by_label(app.selectbox, "Connection").set_value("koon")
    by_label(app.number_input, "K required").set_value(2)
    by_label(app.button, "Apply block changes").click().run()
    by_label(app.button, "Calculate system").click().run()
    assert not app.exception and not app.error
    r = app.session_state.result
    leaf = s.distribution(r.tree["children"][0]["source"])
    from analysis import distribution_values

    p = float(distribution_values(leaf, r.target))
    assert r.reliability == pytest.approx(3 * p * p * (1 - p) + p**3)
    store = ProjectStore(app.session_state.project_path)
    run = store.get_run(app.session_state.project_doc["analyses"][-1]["last_run_id"])
    assert run["result"]["tree"] == r.tree
    assert r.uncertainty["status"] == "available"
    assert len(r.uncertainty["groups"]) == 1  # All three instances use one fitted model.
    assert r.uncertainty["target_lower"] < r.reliability < r.uncertainty["target_upper"]
    assert any(x.label == "Uncertainty details" for x in app.expander)
    assert any(x.label == "Show confidence band" for x in app.toggle)
    from report_builder import report_context

    trace = report_context(app.session_state.project_doc, [run], store.runs())[run["id"]]
    assert any(
        row["Relationship"] == "Pinned model" and row["Model / version"] == "Weibull"
        for row in trace["trace"]
    )
    from reports import build_report

    html, pdf = build_report("Test", [run])
    assert b"Part models" in html
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Calculation trail" in text and "Bearing" in text
    monkeypatch.setattr(
        s, "calculate", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Unexpected recalc"))
    )
    reopened = analysis_app(timeout=60)
    assert not reopened.exception and reopened.metric[0].value == app.metric[0].value
    assert reopened.session_state.result.uncertainty == r.uncertainty
    by_label(reopened.number_input, "System confidence (%)").set_value(90.0).run()
    assert not reopened.metric and any("Inputs changed" in note.value for note in reopened.info)
    restored = ProjectStore(import_project_archive(store.export()))
    assert restored.load()[0]["parts"] == store.load()[0]["parts"]
    assert restored.get_run(run["id"]) == run
    # Updating a Part does not rewrite an existing installed instance's source.
    doc = app.session_state.project_doc
    part = doc["parts"][0]
    old = deepcopy(doc["analyses"][-1]["settings"]["tree"])
    part["model"]["run_id"] = "later"
    assert doc["analyses"][-1]["settings"]["tree"] == old


def test_part_time_units_and_stale_results():
    app = prepared_app()
    by_label(app.button, "Add instance").click().run()
    by_label(app.selectbox, "System time unit").set_value("days").run()
    by_label(app.number_input, "Operating life").set_value(10.0)
    by_label(app.number_input, "Plot through").set_value(50.0)
    by_label(app.button, "Calculate system").click().run()
    assert not app.exception and not app.error
    r = app.session_state.result
    leaf = s.distribution(r.tree["children"][0]["source"])
    from analysis import distribution_values

    assert r.reliability == pytest.approx(float(distribution_values(leaf, 240)))
    curves = r.curves
    np.testing.assert_allclose(curves["FIT"], curves.h / 24 * 1e9)
    by_label(app.number_input, "Operating life").set_value(12.0).run()
    assert not app.metric and any("Inputs changed" in v.value for v in app.info)


def test_nested_groups_and_fault_truth_agree():
    leaves = [{"id": str(i), "kind": "part", "name": str(i)} for i in range(4)]
    branch = {"id": "redundant", "kind": "parallel", "children": leaves[1:]}
    tree = {"id": "system", "kind": "series", "children": [leaves[0], branch]}
    for bits in itertools.product([0.0, 1.0], repeat=4):
        models = {
            str(i): lambda t, b=b: (np.array([b]), np.array([0.0])) for i, b in enumerate(bits)
        }
        r, _ = s.evaluate(tree, np.array([10.0]), models)
        failure = (not bits[0]) or all(not b for b in bits[1:])
        assert bool(1 - r[0]) == failure


@pytest.mark.parametrize("dual", [False, True])
def test_alt_model_conditions_units_and_equations(dual):
    from test_mission_workspace import run_for

    from alt import (
        ALT_SETTINGS,
        ALT_VIEW,
        DUAL_SETTINGS,
        DUAL_VIEW,
        alt_example,
        dual_example,
        fit_alt,
    )
    from mission_workspace import source_from_run

    name = "Weibull / Power Exponential" if dual else "Weibull / Exponential"
    fit = fit_alt(
        dual_example() if dual else alt_example(),
        [name],
        **({"stress_unit2": "%RH"} if dual else {}),
    )
    settings = DUAL_SETTINGS if dual else ALT_SETTINGS
    view = DUAL_VIEW if dual else ALT_VIEW
    source = source_from_run(run_for(fit, settings, view), name)
    node = {"id": "one", "kind": "part", "name": "ALT Part", "source": source}
    t = 10.0
    result = s.calculate({**s.SETTINGS, "tree": node, "unit": "days"}, {**s.VIEW, "mission": t})
    stresses = (
        [view["use_stress"] + 273.15, view["use_stress2"]] if dual else view["use_stress"] + 273.15
    )
    f = fit.fits[name]
    scale = np.exp(f.loglife(stresses)[0])
    assert result.reliability == pytest.approx(np.exp(-((t * 24 / scale) ** f.parameters["beta"])))
    assert "298.15" in s.alt_equations(source)[2]
    assert "240 hours" in s.substitution(node, result)
    with pytest.raises(ValueError, match="unit"):
        s.calculate({**s.SETTINGS, "tree": node, "unit": "cycles"}, s.VIEW)


def test_create_analysis_from_part_keeps_ownership():
    app = prepared_app()
    by_label(app.button, "Parts").click().run()
    by_label(app.button, "New analysis").click().run()
    by_label(app.selectbox, "Analysis workspace").set_value("life").run()
    by_label(app.text_input, "New analysis name").set_value("Bearing follow-up")
    by_label(app.button, "Create analysis").click().run()
    assert not app.exception
    doc = app.session_state.project_doc
    assert doc["analyses"][-1]["part_id"] == doc["parts"][0]["id"]
    assert any("Part · Bearing" in c.value for c in app.caption)


def test_installation_requires_existing_part_and_keeps_pinned_instances():
    tree = deepcopy(s.SETTINGS["tree"])
    part = {
        "id": "known",
        "name": "Motor",
        "revision": "A",
        "model": {"model": "Weibull", "run_id": "saved"},
    }
    with pytest.raises(ValueError, match="existing Part"):
        s.install_part(tree, tree["id"], "unknown", [part])
    with pytest.raises(ValueError, match="saved system model"):
        s.install_part(tree, tree["id"], "known", [{**part, "model": None}])
    first = s.install_part(tree, tree["id"], "known", [part])
    second = s.install_part(first, tree["id"], "known", [part])
    assert tree["children"] == [] and len(second["children"]) == 2
    assert [n["name"] for n in second["children"]] == ["Motor 1", "Motor 2"]
    assert len({n["id"] for n in second["children"]}) == 2
    assert all(n["part_id"] == "known" for n in second["children"])
    part["model"]["run_id"] = "newer"
    assert all(n["source"]["run_id"] == "saved" for n in second["children"])


def test_system_library_has_inline_editor_without_changing_active_analysis():
    from test_app import open_project_analysis
    from test_organization import select_system

    app = AppTest.from_file(str(APP), default_timeout=60).run()
    doc = app.session_state.project_doc
    origin = next(a for a in doc["analyses"] if a["workspace"] == "life")
    open_project_analysis(app, origin["id"])
    original = deepcopy(app.session_state.project_doc["analyses"][0])
    by_label(app.button, "Systems").click().run()
    system = app.session_state.project_doc["systems"][0]
    select_system(app, system["id"])
    assert not app.exception
    assert by_label(app.text_input, "Group name").value == system["name"]
    assert by_label(app.selectbox, "Existing part").options
    assert by_label(app.button, "Add instance")
    store = ProjectStore(app.session_state.project_path)
    before, version, _ = store.load()
    analysis = next(a for a in before["analyses"] if a["id"] == system["analysis_id"])
    child = analysis["settings"]["tree"]["children"][0]
    by_label(app.selectbox, "Selected block").set_value(child["id"]).run()
    assert not app.exception
    assert app.session_state.organization_page == "system"
    assert app.session_state.project_doc["active_analysis"] == origin["id"]
    assert by_label(app.text_input, "Instance name").value == child["name"]
    assert store.load()[:2] == (before, version)  # Selection never saves or navigates.
    by_label(app.text_input, "Instance name").set_value("Controller at inlet")
    by_label(app.button, "Apply block changes").click().run()
    assert not app.exception
    saved = store.load()[0]
    updated = next(a for a in saved["analyses"] if a["id"] == system["analysis_id"])
    assert updated["settings"]["tree"]["children"][0]["name"] == "Controller at inlet"
    assert next(a for a in saved["analyses"] if a["id"] == origin["id"]) == original
    assert saved["parts"] == before["parts"]
    by_label(app.selectbox, "Selected block").set_value(updated["settings"]["tree"]["id"]).run()
    by_label(app.button, "Add instance").click().run()
    assert not app.exception
    saved = store.load()[0]
    updated = next(a for a in saved["analyses"] if a["id"] == system["analysis_id"])
    added = updated["settings"]["tree"]["children"][-1]
    assert added["part_id"] in {p["id"] for p in saved["parts"]}
    assert len(saved["parts"]) == 3
