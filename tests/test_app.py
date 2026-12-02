from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"


def by_label(elements, label):
    return next(item for item in elements if item.label == label)


def overview(app):
    """Navigate explicitly now that project actions live on Project Overview."""
    if any(x.label == "Project overview" for x in app.button):
        by_label(app.button, "Project overview").click().run()


def project_page(app, page):
    if any(x.label == "Return to analysis" for x in app.button) and not any(
        x.label == "Project page" for x in app.radio
    ):
        by_label(app.button, "Return to analysis").click().run()
    overview(app)
    selector = by_label(app.radio, "Project page")
    if selector.value != page:
        selector.set_value(page).run()


def new_analysis_page(app):
    if not app.session_state.project_doc["analyses"]:
        by_label(app.button, "Parts").click().run()
        by_label(app.button, "New part").click().run()
        by_label(app.text_input, "Part name").set_value("Test article")
        by_label(app.button, "Create part").click().run()
    if not any(x.label == "New analysis" for x in app.button):
        open_project_analysis(app, app.session_state.project_doc["active_analysis"])
    by_label(app.button, "New analysis").click().run()


def dataset_settings(app):
    if any(x.label == "Return to analysis" for x in app.button):
        by_label(app.button, "Return to analysis").click().run()
    by_label(app.button, "Dataset settings").click().run()


def test_example_settings_mission_and_stale_results():
    app = analysis_app(timeout=45)
    assert not app.exception
    assert not app.error
    assert app.metric[0].value == "66.0%"
    assert app.metric[1].value == "517.4"
    by_label(app.number_input, "Estimate survival at (hours)").set_value(0).run()
    assert app.metric[0].value == "100.0%"
    by_label(app.selectbox, "Model to explore").select("Exponential").run()
    assert not app.exception
    assert app.metric[1].value != "517.4"
    by_label(app.selectbox, "Confidence level").select(90).run()
    assert len(app.metric) == 0
    assert any("settings have changed" in note.value for note in app.info)
    by_label(app.button, "Run analysis →").click().run()
    assert len(app.metric) == 3
    assert not app.exception


def test_paste_data_and_reject_invalid_input():
    app = analysis_app(timeout=45)
    by_label(app.text_area, "Failure times").set_value("10, 20, 30, 40")
    by_label(app.text_area, "Censored times (optional)").set_value("50, 60")
    by_label(app.button, "Use pasted data").click().run()
    assert not app.exception
    assert len(app.metric) == 0  # Imported data never reuse the sample results.
    by_label(app.button, "Run analysis →").click().run()
    assert len(app.metric) == 3
    assert not app.exception
    assert app.session_state.data.Time.tolist() == [10, 20, 30, 40, 50, 60]
    by_label(app.text_area, "Failure times").set_value("1, -2, 3")
    by_label(app.button, "Use pasted data").click().run()
    assert any("greater than zero" in error.value for error in app.error)
    assert app.session_state.data.Time.tolist() == [10, 20, 30, 40, 50, 60]


def test_editing_data_invalidates_results_and_empty_models_is_guided():
    app = analysis_app(timeout=45)
    app.session_state[f"editor_{app.session_state.revision}"] = {
        "edited_rows": {0: {"Time": 500.0}},
        "added_rows": [],
        "deleted_rows": [],
    }
    app.run()
    assert len(app.metric) == 0
    # AppTest does not implement data-editor interaction: supply the browser's
    # persisted edit payload again on the next simulated widget event.
    app.session_state[f"editor_{app.session_state.revision}"] = {
        "edited_rows": {0: {"Time": 500.0}},
        "added_rows": [],
        "deleted_rows": [],
    }
    by_label(app.button, "Run analysis →").click().run()
    assert len(app.metric) == 3
    assert app.metric[1].value != "517.4"
    by_label(app.multiselect, "Distributions to fit").set_value([]).run()
    assert len(app.metric) == 0
    assert any("Select at least one distribution" in note.value for note in app.info)


def test_chart_toggle_defaults_and_model_switching():
    app = analysis_app(timeout=45)
    assert by_label(app.toggle, "Data points").value is True
    assert by_label(app.toggle, "Fitted curve CI").value is True
    assert by_label(app.toggle, "Kaplan–Meier").value is False
    assert by_label(app.toggle, "Kaplan–Meier CI").value is False
    fingerprint = app.session_state.analysis_key
    by_label(app.toggle, "Kaplan–Meier CI").set_value(True).run()
    by_label(app.toggle, "Kaplan–Meier").set_value(True).run()
    for model in ["Lognormal", "Exponential", "Gamma", "Weibull"]:
        by_label(app.selectbox, "Model to explore").select(model).run()
        assert not app.exception
        assert len(app.metric) == 3
    assert app.session_state.analysis_key == fingerprint


def open_project_analysis(app, analysis_id):
    """Use the overview's actual row-selection/open flow in workflow tests."""
    project_page(app, "Overview")
    by_label(app.text_input, "Search project work").set_value("")
    by_label(app.selectbox, "Filter by type").set_value("All types").run()
    doc = app.session_state.project_doc
    import json

    selection = json.dumps(
        {
            "selection": {
                "rows": [[a["id"] for a in doc["analyses"]].index(analysis_id)],
                "columns": [],
                "cells": [],
            }
        }
    )

    def select_row():
        payload = app._tree.get_widget_states()
        payload.widgets.add(id=app.dataframe[0].proto.id, string_value=selection)
        app._run(payload)

    select_row()
    by_label(app.button, "Open selected analysis").click()
    select_row()
    return app


def analysis_app(timeout=60):
    """Start existing workflow tests with an explicit, owned sample fixture.

    The production entry point uses the compact Cooling unit example and starts
    on Overview; tests of that entry point live in test_organization.py.
    """
    from analysis import fit_models, sample_data
    from example_project import snapshot
    from life_data import with_counts
    from organization import assign, migrate, owner_key
    from parts import create_part
    from projects import ProjectStore, list_projects, new_project, project_root

    available, _ = list_projects()
    if not available:
        doc = new_project("My first project", with_counts(sample_data()))
        part = create_part(doc, "Test article")
        assign(doc, doc["analyses"][0], "part:" + part["id"])
        migrate(doc)
        result = fit_models(sample_data(), doc["analyses"][0]["settings"]["models"])
        run = snapshot(doc, doc["analyses"][0], result)
        doc["analyses"][0]["last_run_id"] = run["id"]
        ProjectStore(project_root() / doc["id"]).save(doc, 0, run=run)
    else:
        # Existing fixtures that predate ownership declare a test owner here,
        # instead of relying on production migration to guess one.
        store = ProjectStore(available[0]["path"])
        doc, version, _ = store.load()
        migrate(doc)
        unowned = [a for a in doc["analyses"] if not owner_key(a)]
        if unowned:
            part = create_part(doc, "Test article")
            for a in unowned:
                assign(doc, a, "part:" + part["id"])
            migrate(doc)
            store.save(doc, version)
    app = AppTest.from_file(str(APP), default_timeout=timeout).run()
    assert not app.exception
    if app.session_state.project_doc["active_analysis"]:
        open_project_analysis(app, app.session_state.project_doc["active_analysis"])
    return app


def navigate(app, workspace):
    """Explicitly create missing test work through the owner-scoped UI."""
    from organization import owner_key
    from projects import workspace_group

    doc = app.session_state.project_doc
    current = next(a for a in doc["analyses"] if a["id"] == doc["active_analysis"])
    matches = [
        a
        for a in doc["analyses"]
        if workspace_group(a["workspace"]) == workspace and owner_key(a) == owner_key(current)
    ]
    if matches:
        if not any(s.label == "Workspace" for s in app.selectbox):
            open_project_analysis(app, matches[-1]["id"])
        else:
            by_label(app.selectbox, "Workspace").set_value(workspace).run()
        return app
    if workspace == "system":
        by_label(app.button, "Systems").click().run()
        by_label(app.button, "New system").click().run()
        by_label(app.text_input, "System name").set_value("Test system")
        by_label(app.button, "Create system").click().run()
        by_label(app.button, "Open system analysis").click().run()
        return app
    if not any(b.label == "New analysis" for b in app.button):
        open_project_analysis(app, current["id"])
    by_label(app.button, "New analysis").click().run()
    by_label(app.selectbox, "Analysis workspace").set_value(workspace).run()
    name = {
        "planning": "Test plan",
        "explorer": "Distribution scenario",
        "repairable": "Repairable analysis",
        "alt": "ALT analysis",
        "physics": "Fatigue analysis",
        "stress_strength": "Stress–strength analysis",
        "mission": "Mission analysis",
    }.get(workspace, "Life analysis")
    by_label(app.text_input, "New analysis name").set_value(name)
    by_label(app.button, "Create analysis").click().run()
    if workspace == "alt":
        by_label(app.button, "Load temperature example").click().run()
        by_label(app.button, "Run ALT analysis →").click().run()
    if workspace == "repairable":
        by_label(app.button, "Load example").click().run()
    return app
