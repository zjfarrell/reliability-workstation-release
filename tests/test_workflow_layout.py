from copy import deepcopy

import pandas as pd
import pytest
from test_app import analysis_app, by_label, navigate

from analysis import sample_data
from projects import ProjectStore, frame_rows, new_analysis, new_project, project_root


@pytest.mark.parametrize(
    "workspace,mode",
    [
        ("life", None),
        ("alt", None),
        ("alt_dual", None),
        ("mission", None),
        ("repairable", None),
        ("maintenance", None),
        ("explorer", None),
        ("stress_strength", None),
        ("physics", None),
        ("physics_strain", None),
        ("physics_crack", None),
        ("physics_mechanism", None),
        *[
            ("planning", mode)
            for mode in [
                "Plan a test",
                "Plan test duration",
                "MTBF / MTTF",
                "Sequential testing",
                "Evaluate a test",
            ]
        ],
    ],
)
def test_setup_is_visible_in_main_and_sidebar_only_navigates(workspace, mode):
    data = sample_data() if workspace == "life" else pd.DataFrame(columns=["Time", "Status"])
    if workspace in {"alt", "alt_dual"}:
        from alt import alt_example, dual_example

        data = dual_example() if workspace == "alt_dual" else alt_example()
    elif workspace == "repairable":
        from repairable import example

        data = example()
    doc = new_project("Layout check", data, workspace)
    if mode:
        doc["analyses"][0]["settings"]["mode"] = mode
    ProjectStore(project_root() / doc["id"]).save(doc, 0)
    app = analysis_app(timeout=90)
    assert not app.exception
    assert not app.sidebar.number_input and not app.sidebar.text_input
    assert not app.sidebar.multiselect and not app.sidebar.checkbox
    assert {w.label for w in app.sidebar.selectbox} <= {
        "Project",
        "Analysis",
        "Workspace",
        "Analysis type",
    }
    for expander in app.expander:
        # Only optional fitting choices remain collapsed input sections.
        if expander.number_input or expander.multiselect or expander.text_area:
            assert expander.label == "Advanced fitting options"
    assert app.main.number_input or app.main.multiselect or app.main.selectbox
    assert not {"Projects", "Reports"} & {t.label for t in app.tabs}
    assert {"Analysis name"} <= {i.label for i in app.text_input}
    assert "Analysis notes" in {i.label for i in app.text_area}
    assert not {"Project name", "New project name", "Report title"} & {
        i.label for i in app.text_input
    }
    assert "Create report from this analysis" in {b.label for b in app.button}


def test_dataset_switch_keeps_old_data_and_results_and_exposes_shared_users():
    doc = new_project("Shared data", sample_data())
    first = doc["analyses"][0]
    original_id = first["dataset_id"]
    doc["analyses"].append(new_analysis(original_id, "Comparison fit"))
    target = {
        "id": "replacement-data",
        "name": "Second test",
        "workspace": "life",
        "rows": frame_rows(
            pd.DataFrame(
                {"Time": [10.0, 20.0, 30.0, 40.0, 50.0], "Status": ["Failed"] * 5, "Count": [1] * 5}
            )
        ),
    }
    doc["datasets"].append(target)
    path = project_root() / doc["id"]
    ProjectStore(path).save(doc, 0)
    app = analysis_app(timeout=90)
    by_label(app.button, "Run analysis →").click().run()
    old_run = app.session_state.project_doc["analyses"][0]["last_run_id"]
    original_rows = deepcopy(app.session_state.project_doc["datasets"][0]["rows"])
    assert any("Shared with: Comparison fit" in x.value for x in app.caption)
    by_label(app.selectbox, "Project dataset").set_value(target["id"]).run()
    assert app.session_state.project_doc["analyses"][0]["dataset_id"] == original_id
    by_label(app.button, "Use selected dataset").click().run()
    assert not app.exception
    assert app.session_state.data.Time.tolist() == [10.0, 20.0, 30.0, 40.0, 50.0]
    saved, *_ = ProjectStore(path).load()
    assert saved["datasets"][0]["rows"] == original_rows
    assert saved["analyses"][1]["dataset_id"] == original_id
    assert saved["analyses"][0]["last_run_id"] == old_run
    assert ProjectStore(path).get_run(old_run)["data"] == original_rows
    assert any("settings have changed" in x.value for x in app.info)
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception and not app.error
    reopened = analysis_app(timeout=90)
    assert by_label(reopened.selectbox, "Project dataset").value == target["id"]
    assert len(reopened.metric) == 3


def test_source_navigation_resets_browser_identity_and_preserves_editable_copy():
    app = analysis_app(timeout=90)
    life_id = app.session_state.project_doc["active_analysis"]
    navigate(app, "explorer")
    from explorer import saved_sources

    sources = saved_sources(ProjectStore(app.session_state.project_path).runs())
    by_label(app.selectbox, "Model source").set_value(
        next(k for k, v in sources.items() if v["model"] == "Weibull")
    ).run()
    by_label(app.button, "Use saved parameters").click().run()
    assert not app.exception and not app.error
    copied = deepcopy(app.session_state.p_e_source)
    by_label(app.number_input, "Scenario A · Scale α").set_value(2500.0).run()
    assert any(c.value.startswith("Modified copy ·") for c in app.caption)
    old_navigation_key = by_label(app.selectbox, "Workspace").key
    by_label(app.button, "Open source analysis").click().run()
    assert app.session_state.project_doc["active_analysis"] == life_id
    assert by_label(app.selectbox, "Workspace").value == "life"
    assert by_label(app.selectbox, "Workspace").key != old_navigation_key
    navigate(app, "explorer")
    assert not app.exception and not app.error
    assert by_label(app.number_input, "Scenario A · Scale α").value == 2500.0
    assert app.session_state.p_e_source == copied
