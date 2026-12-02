"""Part selection must follow identity, never a displayed name or row position."""

import json

from streamlit.testing.v1 import AppTest
from test_app import APP, by_label

from analysis import sample_data
from parts import create_part
from projects import ProjectStore, new_project, project_root


def select_part(app, part_id, visible=None):
    component = next(e for e in app.get("component_instance") if "parts_table_" in e.proto.id)
    states = app._tree.get_widget_states()
    event = {
        "nodes": [{"data": {"Part ID": part_id}, "isSelected": True}] if part_id else [],
        "eventData": {"type": "selectionChanged"},
    }
    if visible is not None:
        event["rowIdsAfterFilter"] = visible
    states.widgets.add(id=component.proto.id, json_value=json.dumps(event))
    return app._run(states)


def test_selection_drives_details_and_saves_the_correct_part():
    doc = new_project("Parts", sample_data())
    first = create_part(doc, "Bearing", "001", "A")
    second = create_part(doc, "Bearing", "002", "B")
    ProjectStore(project_root() / doc["id"]).save(doc, 0)
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    by_label(app.button, "Parts").click().run()
    assert not app.exception
    assert not any(x.label == "Part" for x in app.selectbox)
    assert not app.tabs
    select_part(app, second["id"])
    assert not app.exception
    assert by_label(app.text_input, "Number").value == "002"
    by_label(app.text_input, "Name").set_value("Updated bearing")
    by_label(app.button, "Save part details").click().run()
    assert not app.exception
    saved = ProjectStore(app.session_state.project_path).load()[0]
    assert saved["parts"][0] == first
    assert saved["parts"][1]["name"] == "Updated bearing"
    select_part(app, first["id"])
    assert by_label(app.text_input, "Number").value == "001"
    assert by_label(app.text_input, "Name").value == "Bearing"
    select_part(app, first["id"], visible=[second["id"]])
    assert not app.tabs
    select_part(app, None)
    assert not app.tabs


def test_new_part_opens_and_clears_the_previous_search():
    doc = new_project("Parts", sample_data())
    create_part(doc, "Old part")
    ProjectStore(project_root() / doc["id"]).save(doc, 0)
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    by_label(app.button, "Parts").click().run()
    by_label(app.text_input, "Search parts").set_value("Old").run()
    by_label(app.button, "New part").click().run()
    by_label(app.text_input, "Part name").set_value("New part")
    by_label(app.text_input, "Part number").set_value("003")
    by_label(app.button, "Create part").click().run()
    assert not app.exception
    assert by_label(app.text_input, "Search parts").value == ""
    assert by_label(app.text_input, "Name").value == "New part"
    assert by_label(app.text_input, "Number").value == "003"
