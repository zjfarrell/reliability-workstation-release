import pytest
from test_app import analysis_app, by_label, new_analysis_page, overview, project_page

from projects import ProjectStore, import_project_archive


def test_overview_recovers_metadata_after_widget_cleanup():
    app = analysis_app(timeout=90)
    del app.session_state["p_project_name"]
    app.session_state.project_overview = True
    app.run()
    project_page(app, "Project Settings")
    assert not app.exception
    assert by_label(app.text_input, "Project name").value == "My first project"
    by_label(app.button, "Prepare project ZIP").click().run()
    assert ProjectStore(app.session_state.project_path).load()[0]["name"] == "My first project"


@pytest.mark.parametrize("edited_time", [555.0, None])
def test_overview_preserves_pending_table_edits_through_export_and_return(edited_time):
    app = analysis_app(timeout=90)
    by_label(app.text_input, "Analysis name").set_value("Bearing trial").run()
    by_label(app.text_input, "Dataset name").set_value("Bearing observations").run()
    by_label(app.text_area, "Analysis notes").set_value("Awaiting final observation.").run()
    revision = app.session_state.revision
    app.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"Time": edited_time}},
        "added_rows": [{"Time": 7000.0, "Status": "Censored", "Count": 1}],
        "deleted_rows": [],
    }
    project_page(app, "Project Settings")
    assert not app.exception and not app.error
    by_label(app.text_input, "Project name").set_value("Bearing project").run()
    by_label(app.button, "Prepare project ZIP").click().run()
    source = ProjectStore(app.session_state.project_path)
    saved, *_ = source.load()
    imported, *_ = ProjectStore(import_project_archive(app.session_state.project_export)).load()
    assert imported == saved
    rows = saved["datasets"][0]["rows"]
    assert rows[0]["Time"] == edited_time
    assert rows[-1]["Time"] == 7000.0
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception
    assert by_label(app.text_input, "Analysis name").value == "Bearing trial"
    assert by_label(app.text_input, "Dataset name").value == "Bearing observations"
    assert by_label(app.text_area, "Analysis notes").value == "Awaiting final observation."
    assert source.load()[0]["datasets"][0]["rows"] == rows
    # Repeat after widget cleanup: the added row must not be lost or duplicated.
    overview(app)
    by_label(app.button, "Return to analysis").click().run()
    assert source.load()[0]["datasets"][0]["rows"] == rows


def test_report_shortcut_selects_current_analysis_and_keeps_saved_results(monkeypatch):
    app = analysis_app(timeout=90)
    original_run = app.session_state.project_doc["analyses"][0]["last_run_id"]
    new_analysis_page(app)
    by_label(app.text_input, "New analysis name").set_value("Second fit")
    by_label(app.selectbox, "Dataset").set_value(app.session_state.project_doc["datasets"][0]["id"])
    by_label(app.button, "Create analysis").click().run()
    by_label(app.button, "Run analysis →").click().run()
    current_run = app.session_state.project_doc["analyses"][-1]["last_run_id"]
    monkeypatch.setattr(
        "analysis.fit_models", lambda *a, **k: pytest.fail("Reporting must not refit")
    )
    by_label(app.button, "Create report from this analysis").click().run()
    assert not app.exception and not app.error
    assert app.subheader[0].value == "Project reports"
    project_page(app, "Reports")
    assert by_label(app.multiselect, "Saved analyses").value == [current_run]
    by_label(app.button, "Generate report").click().run()
    store = ProjectStore(app.session_state.project_path)
    assert len(store.reports()) == 1
    assert store.get_run(original_run) and store.get_run(current_run)
    by_label(app.button, "Return to analysis").click().run()
    assert by_label(app.text_input, "Analysis name").value == "Second fit"


def test_create_project_and_choose_analysis_workspace_from_overview():
    app = analysis_app(timeout=90)
    original_path = app.session_state.project_path
    project_page(app, "Project Settings")
    by_label(app.text_input, "New project name").set_value("Mission study")
    by_label(app.button, "Create project").click().run()
    assert not app.exception and app.session_state.project_overview
    new_path = app.session_state.project_path
    assert new_path != original_path
    new_analysis_page(app)
    by_label(app.selectbox, "Analysis workspace").set_value("mission").run()
    by_label(app.text_input, "New analysis name").set_value("Operating profile")
    by_label(app.button, "Create analysis").click().run()
    assert not app.exception and not app.error
    assert not app.session_state.project_overview
    assert by_label(app.selectbox, "Workspace").value == "mission"
    assert by_label(app.text_input, "Analysis name").value == "Operating profile"
    project_page(app, "Project Settings")
    by_label(app.selectbox, "Project").set_value(original_path).run()
    assert not app.exception and not app.error
    project_page(app, "Project Settings")
    assert by_label(app.text_input, "Project name").value == "My first project"
    project_page(app, "Reports")
    assert by_label(app.multiselect, "Saved analyses").value
    by_label(app.selectbox, "Project").set_value(new_path).run()
    project_page(app, "Project Settings")
    assert by_label(app.text_input, "Project name").value == "Mission study"
    assert not app.exception and not app.error


def test_project_pages_keep_editors_in_analysis_workspaces():
    app = analysis_app(timeout=90)
    project_page(app, "Overview")
    assert by_label(app.radio, "Project page").options == [
        "Overview",
        "Project Settings",
        "Reports",
    ]
    assert {"Project work"} <= {x.value for x in app.subheader}
    assert "Belongs to" in app.dataframe[0].value
    assert {x.label for x in app.text_input} == {"Search project work"}
    assert not app.text_area and not app.tabs
    assert not any(
        x.label in {"Create dataset", "Create profile", "Create maintenance plan"}
        for x in app.button
    )
    project_page(app, "Project Settings")
    assert {x.label for x in app.text_input} == {"Project name", "New project name"}
    assert not any(x.label == "Saved analyses" for x in app.multiselect)
    project_page(app, "Reports")
    assert {x.label for x in app.text_input} == {"Report title"}
    assert by_label(app.multiselect, "Saved analyses").value
    by_label(app.button, "Return to analysis").click().run()
    assert by_label(app.text_input, "Analysis name")
    assert by_label(app.text_input, "Dataset name")
    assert not app.exception and not app.error
