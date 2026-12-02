import json
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest
from test_app import APP, by_label
from test_parts_table import select_part

from analysis import sample_data
from organization import (
    assign,
    create_owned_analysis,
    create_system,
    empty_project,
    migrate,
    owner_key,
    unassigned,
)
from parts import create_part
from projects import ProjectStore, import_project_archive, new_project, project_root


def select_system(app, identity):
    component = next(e for e in app.get("component_instance") if "systems_table_" in e.proto.id)
    payload = app._tree.get_widget_states()
    payload.widgets.add(
        id=component.proto.id,
        json_value=json.dumps(
            {
                "nodes": [{"data": {"Part ID": identity}, "isSelected": True}],
                "eventData": {"type": "selectionChanged"},
            }
        ),
    )
    return app._run(payload)


def test_migration_preserves_existing_work_and_does_not_guess():
    doc = new_project("Legacy", sample_data())
    part = create_part(doc, "Motor")
    doc["analyses"][0]["part_id"] = part["id"]
    original = deepcopy(doc["analyses"][0])
    from projects import new_analysis

    unknown = new_analysis(doc["datasets"][0]["id"], "Unknown data")
    system = new_analysis(doc["datasets"][0]["id"], "Cooling arrangement", "system")
    doc["analyses"] += [unknown, system]
    migrate(doc)
    assert doc["analyses"][0] == original
    assert owner_key(unknown) is None
    assert owner_key(system) == "system:" + doc["systems"][0]["id"]
    before = deepcopy(doc)
    migrate(doc)
    assert doc == before
    assert [(kind, item["id"]) for kind, item in unassigned(doc)] == [("analysis", unknown["id"])]


def test_ownership_creation_and_cross_owner_profile_reuse():
    doc = empty_project("Test")
    p = create_part(doc, "Fan")
    s = create_system(doc, "Cooling")
    key = "part:" + p["id"]
    system = "system:" + s["id"]
    for workspace in ["life", "planning", "mission", "repairable", "alt", "physics"]:
        a = create_owned_analysis(doc, key, workspace, workspace)
        assert owner_key(a) == key
    profile = doc["profiles"][0]
    assign(doc, profile, system)
    migrate(doc)
    assert owner_key(profile) == system
    assert len(doc["profiles"]) == 1
    assert not unassigned(doc)
    with pytest.raises(ValueError, match="Choose a Part or System"):
        create_owned_analysis(doc, None, "Orphan", "life")
    with pytest.raises(ValueError, match="System"):
        assign(doc, doc["analyses"][0], key)
    assert create_owned_analysis(doc, system, "Diagram", "system")["id"] == s["analysis_id"]
    assert len(doc["systems"]) == 1


def test_empty_project_round_trip(tmp_path):
    doc = empty_project("Empty")
    path = tmp_path / "empty"
    store = ProjectStore(path)
    store.save(doc, 0)
    restored = ProjectStore(import_project_archive(store.export())).load()[0]
    assert restored == doc


def test_example_has_owned_results_and_shared_profile():
    from example_project import build_example

    store = ProjectStore(build_example(project_root()))
    doc, *_ = store.load()
    assert (len(doc["parts"]), len(doc["systems"]), len(doc["analyses"])) == (3, 1, 7)
    assert not unassigned(doc)
    assert all(r["owner"] for r in store.runs())
    profile = doc["profiles"][0]
    users = [
        a
        for a in doc["analyses"]
        if (a["settings"].get("profile") or {}).get("id") == profile["id"]
    ]
    assert len(users) == 2 and len({owner_key(a) for a in users}) == 2
    old = deepcopy(store.runs())
    migrate(doc)
    assert store.runs() == old
    from model_library import catalog, create_duration

    source = next(ref for ref in catalog(store.runs()).values() if ref["model"] == "Weibull")
    new = create_duration(doc, source)
    assert owner_key(new["analyses"][-1]) == owner_key(
        next(a for a in doc["analyses"] if a["id"] == source["analysis_id"])
    )
    from mission_workspace import create_analysis, create_test_plan

    new = create_analysis(doc, doc["parts"][-1]["model"])
    assert owner_key(new["analyses"][-1]) == "part:" + doc["parts"][-1]["id"]
    assert owner_key(new["profiles"][-1]) == owner_key(new["analyses"][-1])
    run = next(r for r in store.runs() if r["workspace"] == "mission")
    new = create_test_plan(doc, run)
    assert owner_key(new["analyses"][-1]) == owner_key(
        next(a for a in doc["analyses"] if a["id"] == run["analysis_id"])
    )


def test_library_navigation_and_owned_creation():
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    assert app.title[0].value == "Example · Cooling unit"
    assert len(app.sidebar.selectbox) == 1
    by_label(app.button, "Parts").click().run()
    part = app.session_state.project_doc["parts"][0]
    select_part(app, part["id"])
    assert not app.exception
    assert {"Analyses & data", "Test plans", "Mission profiles", "System model"} <= {
        t.label for t in app.tabs
    }
    by_label(app.button, "New analysis").click().run()
    assert by_label(app.selectbox, "Belongs to").value == "part:" + part["id"]
    by_label(app.text_input, "New analysis name").set_value("Controller follow-up")
    by_label(app.button, "Create analysis").click().run()
    assert not app.exception
    a = app.session_state.project_doc["analyses"][-1]
    assert a["part_id"] == part["id"]
    assert by_label(app.selectbox, "Workspace").options == ["Life data"]
    by_label(app.button, "← " + part["name"]).click().run()
    assert by_label(app.text_input, "Name").value == part["name"]
    by_label(app.button, "Systems").click().run()
    system = app.session_state.project_doc["systems"][0]
    select_system(app, system["id"])
    assert not app.exception
    by_label(app.button, "Open system analysis").click().run()
    assert not app.exception
    assert app.title[0].value == "System Reliability"
    assert set(by_label(app.selectbox, "Workspace").options) == {
        "System reliability",
        "Mission profiles",
        "Test planning",
    }
    from test_navigation import replay_selection

    retained = {}
    count = len(app.session_state.project_doc["analyses"])
    for workspace in ["planning", "mission", "system", "planning", "system"]:
        replay_selection(app, retained, "Workspace", workspace)
        active = next(
            a
            for a in app.session_state.project_doc["analyses"]
            if a["id"] == app.session_state.project_doc["active_analysis"]
        )
        assert active["system_id"] == system["id"]
        assert len(app.session_state.project_doc["analyses"]) == count
    assert not app.exception


def test_assignment_is_explicit_and_empty_project_has_creation_paths():
    doc = new_project("Legacy", sample_data())
    create_part(doc, "Motor")
    ProjectStore(project_root() / doc["id"]).save(doc, 0)
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    by_label(app.button, "Assign existing work").click().run()
    by_label(app.button, "Assign").click().run()
    assert not app.exception and not unassigned(app.session_state.project_doc)
    by_label(app.button, "Project overview").click().run()
    by_label(app.radio, "Project page").set_value("Project Settings").run()
    by_label(app.text_input, "New project name").set_value("Fresh")
    by_label(app.button, "Create project").click().run()
    assert not app.exception
    assert app.session_state.project_doc["analyses"] == []
    by_label(app.button, "Systems").click().run()
    by_label(app.button, "New system").click().run()
    by_label(app.text_input, "System name").set_value("New assembly")
    by_label(app.button, "Create system").click().run()
    assert not app.exception
    assert app.session_state.project_doc["systems"][0]["name"] == "New assembly"


def test_shared_profile_is_read_only_until_copied_to_current_owner():
    from test_app import open_project_analysis

    app = AppTest.from_file(str(APP), default_timeout=60).run()
    doc = app.session_state.project_doc
    profile = deepcopy(doc["profiles"][0])
    fan = next(a for a in doc["analyses"] if a["workspace"] == "mission" and a.get("part_id"))
    open_project_analysis(app, fan["id"])
    assert not app.exception
    assert by_label(app.text_input, "Profile name").disabled
    by_label(app.button, "Duplicate profile").click().run()
    assert not app.exception
    assert not by_label(app.text_input, "Profile name").disabled
    doc = app.session_state.project_doc
    assert next(p for p in doc["profiles"] if p["id"] == profile["id"]) == profile
    assert owner_key(app.session_state.p_profile) == owner_key(fan)
    assert app.session_state.p_profile["id"] != profile["id"]
    assert len(doc["profiles"]) == 2
