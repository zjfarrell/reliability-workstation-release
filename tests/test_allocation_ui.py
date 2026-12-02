"""System-to-part navigation, saved requirements, and evidence reuse."""

from copy import deepcopy

import pytest
from test_app import analysis_app, by_label, open_project_analysis
from test_system_reliability import prepared_app

import system_allocation as allocation
from allocation_workflow import assessment
from projects import ProjectStore, import_project_archive


def test_allocate_create_plan_evaluate_return_and_reopen_without_reallocation(monkeypatch):
    app = prepared_app()
    by_label(app.button, "Add instance").click().run()
    by_label(app.button, "Add instance").click().run()
    doc = app.session_state.project_doc
    system_id = doc["active_analysis"]
    by_label(app.button, "Allocate part targets").click().run()
    assert not app.exception and not app.error
    a = next(a for a in app.session_state.project_doc["analyses"] if a["id"] == system_id)
    assert a["last_run_id"] is None
    store = ProjectStore(app.session_state.project_path)
    saved = store.get_run(a["allocation_run_id"])
    assert len(saved["result"]["groups"]) == 1  # Same revision in two physical positions.
    assert saved["result"]["groups"][0]["reliability"] == pytest.approx(0.95**0.5)
    assert saved["result"]["groups"][0]["confidence"] == 0.9
    by_label(app.button, "Create part test plan").click().run()
    assert not app.exception and not app.error
    current = app.session_state.project_doc["analyses"][-1]
    plan_id = current["id"]
    assert current["part_id"] == app.session_state.project_doc["parts"][0]["id"]
    assert current["allocation_requirement"]["allocation_run_id"] == saved["id"]
    assert by_label(app.number_input, "Target reliability (%)").value == pytest.approx(
        100 * 0.95**0.5
    )
    assert any("Plan only" in item.value for item in app.markdown)
    n = app.session_state.result.units
    by_label(app.selectbox, "Task").set_value("Evaluate a test").run()
    by_label(app.number_input, "Units tested").set_value(n).run()
    assert not app.exception and not app.error
    latest = store.get_run(app.session_state.project_doc["analyses"][-1]["last_run_id"])
    assert assessment(latest)["status"] == "Test lower bound meets target"
    by_label(app.button, "Open system allocation").click().run()
    assert app.session_state.project_doc["active_analysis"] == system_id
    assert not app.exception
    assert any("Test lower bound meets target" in str(frame.value) for frame in app.dataframe)
    by_label(app.number_input, "System reliability target (%)").set_value(96.0).run()
    assert by_label(app.button, "Create part test plan").disabled
    assert any("Inputs changed" in note.value for note in app.info)
    monkeypatch.setattr(
        allocation, "calculate", lambda *a, **k: pytest.fail("Unexpected allocation")
    )
    reopened = analysis_app(timeout=60)
    assert not reopened.exception
    assert by_label(reopened.button, "Create part test plan").disabled
    assert store.get_run(saved["id"]) == saved
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(saved["id"]) == saved
    by_label(reopened.button, "Create allocation report").click().run()
    assert not reopened.exception
    assert saved["id"] in by_label(reopened.multiselect, "Saved analyses").value
    open_project_analysis(reopened, plan_id)
    assert not reopened.exception
    assert any("Allocated target" in item.value for item in reopened.caption)


def test_attach_existing_fit_without_refit_and_keep_original_saved_result(monkeypatch):
    app = prepared_app()
    by_label(app.button, "Add instance").click().run()
    by_label(app.button, "Allocate part targets").click().run()
    doc = app.session_state.project_doc
    source = deepcopy(doc["analyses"][0])
    store = ProjectStore(app.session_state.project_path)
    saved_fit = store.get_run(source["last_run_id"])
    before_data = deepcopy(doc["datasets"])
    monkeypatch.setattr("analysis.fit_models", lambda *a, **k: pytest.fail("Unexpected fit"))
    by_label(app.button, "Attach target and open analysis").click().run()
    assert not app.exception and not app.error
    current = app.session_state.project_doc["analyses"][0]
    assert current["settings"] == source["settings"]
    assert app.session_state.project_doc["datasets"] == before_data
    assert current["last_run_id"] != saved_fit["id"]  # New requirement annotation, same fit.
    latest = store.get_run(current["last_run_id"])
    assert latest["result"]["fits"] == saved_fit["result"]["fits"]
    assert latest["allocation_requirement"] == current["allocation_requirement"]
    assert assessment(latest)["status"] == "Model lower bound below target"
    assert store.get_run(saved_fit["id"]) == saved_fit
    by_label(app.button, "Open system allocation").click().run()
    by_label(app.button, "Create part data analysis").click().run()
    assert not app.exception
    empty = app.session_state.project_doc["analyses"][-1]
    assert empty["workspace"] == "life" and empty["last_run_id"] is None
    assert app.session_state.data.empty


def test_unmodeled_parts_arinc_rules_batch_plans_and_infeasible_fixed_target():
    from projects import fingerprint

    app = prepared_app()
    # Use the same durable Parts that the installation selector uses, before any fit exists.
    doc = app.session_state.project_doc
    first = doc["parts"][0]
    first["model"] = None
    second = {**deepcopy(first), "id": "second-part", "name": "Motor"}
    doc["parts"].append(second)
    app.run()
    by_label(app.button, "Add instance").click().run()
    by_label(app.selectbox, "Existing part").set_value(second["id"]).run()
    by_label(app.button, "Add instance").click().run()
    by_label(app.selectbox, "Allocation method").set_value("ARINC").run()
    a = app.session_state.project_doc["analyses"][-1]
    tree = a["settings"]["tree"]
    assert all(not n["source"] for n in tree["children"])
    editor_key = "allocation_" + a["id"] + "_" + fingerprint([], {"tree": tree, "method": "ARINC"})
    app.session_state[editor_key] = {
        "edited_rows": {
            0: {"Historical failure probability (%)": 2.0},
            1: {"Historical failure probability (%)": 1.0},
        },
        "added_rows": [],
        "deleted_rows": [],
    }
    by_label(app.button, "Allocate part targets").click().run()
    assert not app.exception and not app.error
    store = ProjectStore(app.session_state.project_path)
    a = app.session_state.project_doc["analyses"][-1]
    saved = store.get_run(a["allocation_run_id"])
    assert saved["result"]["groups"][0]["reliability"] == pytest.approx(0.95 ** (2 / 3))
    assert not by_label(app.button, "Create test plans for all parts").disabled
    # Submit an infeasible fixed target; the completed allocation stays immutable.
    app.session_state[editor_key] = {
        "edited_rows": {0: {"Fixed target (%)": 80.0}},
        "added_rows": [],
        "deleted_rows": [],
    }
    by_label(app.button, "Allocate part targets").click().run()
    assert any("infeasible" in e.value for e in app.error)
    assert store.get_run(saved["id"]) == saved
    assert by_label(app.button, "Create test plans for all parts").disabled
    app.session_state[editor_key] = {
        "edited_rows": {0: {"Fixed target (%)": None}},
        "added_rows": [],
        "deleted_rows": [],
    }
    by_label(app.button, "Allocate part targets").click().run()
    by_label(app.button, "Create test plans for all parts").click().run()
    assert not app.exception and not app.error
    plans = [
        x for x in app.session_state.project_doc["analyses"] if x.get("allocation_requirement")
    ]
    assert {x["part_id"] for x in plans} == {first["id"], second["id"]}
    assert all(x["workspace"] == "planning" for x in plans)
