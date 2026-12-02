import pytest
from streamlit.proto.WidgetStates_pb2 import WidgetStates
from test_app import analysis_app, by_label, navigate

from analysis import sample_data
from projects import ProjectStore, new_analysis, new_project, project_root

"""Replay navigation values retained by a browser across interrupted reruns."""


def replay_selection(app, retained, label, value):
    selector = by_label(app.selectbox, label)
    selector.set_value(value)
    retained[selector.id] = selector._widget_state
    # Unlike AppTest's default (only the final tree), a browser can still send
    # controls from the intermediate render before st.rerun() completed.
    payload = WidgetStates()
    payload.widgets.extend(retained.values())
    app._run(widget_state=payload, timeout=5)
    assert not app.exception
    assert by_label(app.selectbox, label).value == value


def test_revisiting_workspaces_does_not_replay_old_navigation():
    app = analysis_app(timeout=60)
    for workspace in ["explorer", "planning", "life"]:
        navigate(app, workspace)
    retained = {}
    for workspace in ["explorer", "planning", "explorer", "life", "planning"]:
        replay_selection(app, retained, "Workspace", workspace)
        doc = app.session_state.project_doc
        analysis = next(a for a in doc["analyses"] if a["id"] == doc["active_analysis"])
        assert analysis["workspace"] == workspace
        assert (
            app.title[0].value
            == {
                "explorer": "Distribution Explorer",
                "planning": "Test Planning",
                "life": "Life Data",
            }[workspace]
        )
    key = by_label(app.selectbox, "Workspace").key
    app.run()
    assert by_label(app.selectbox, "Workspace").key == key
    assert by_label(app.selectbox, "Workspace").value == "planning"


@pytest.mark.parametrize(
    "workspace,label,choices",
    [
        (
            "physics",
            "Analysis type",
            ["physics_strain", "physics_crack", "physics", "physics_strain"],
        ),
        ("repairable", "Analysis type", ["maintenance", "repairable", "maintenance"]),
        ("alt", "Number of stresses", [2, 1, 2]),
    ],
)
def test_revisiting_analysis_types_does_not_replay_old_navigation(workspace, label, choices):
    app = analysis_app(timeout=60)
    navigate(app, workspace)
    retained = {}
    for choice in choices:
        replay_selection(app, retained, label, choice)
        assert by_label(app.selectbox, "Workspace").value == workspace


def test_revisiting_projects_and_analyses_ignores_old_choices_and_keeps_edits():
    for name in ["First", "Second"]:
        doc = new_project(name, sample_data())
        doc["analyses"].append(new_analysis(doc["datasets"][0]["id"], "Comparison"))
        ProjectStore(project_root() / doc["id"]).save(doc, 0)
    app = analysis_app(timeout=60)
    current_path = app.session_state.project_path
    other_path = next(str(p) for p in project_root().iterdir() if str(p) != current_path)
    first, second = [a["id"] for a in app.session_state.project_doc["analyses"]]
    by_label(app.text_input, "Analysis name").set_value("Saved before switching").run()
    retained = {}
    for analysis in [second, first, second, first]:
        replay_selection(app, retained, "Analysis", analysis)
        assert app.session_state.project_doc["active_analysis"] == analysis
    assert by_label(app.text_input, "Analysis name").value == "Saved before switching"
    for path in [other_path, current_path, other_path, current_path]:
        replay_selection(app, retained, "Project", path)
        assert app.session_state.project_path == path
    from test_app import open_project_analysis

    open_project_analysis(app, first)
    assert by_label(app.text_input, "Analysis name").value == "Saved before switching"
