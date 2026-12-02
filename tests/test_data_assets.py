from copy import deepcopy

import pandas as pd
import pytest
from test_app import analysis_app, by_label, dataset_settings, project_page

from analysis import sample_data
from data_assets import (
    declare_metadata,
    dependencies,
    duplicate_dataset,
    edit_rows,
    mapped_import,
    metadata,
    start_analysis,
)
from projects import ProjectStore, fingerprint, import_project_archive, new_analysis, new_project


def test_shared_metadata_modes_and_results_are_explicit():
    doc = new_project("Lab", sample_data())
    d = doc["datasets"][0]
    original = deepcopy(doc)
    second = new_analysis(d["id"], "Second")
    second["settings"]["unit"] = "days"
    doc["analyses"].append(second)
    assert metadata(doc, d)[1]
    with pytest.raises(ValueError, match="conflicting units"):
        start_analysis(doc, d["id"], "Third")
    values, _ = metadata(doc, d)
    values["unit"] = "days"
    updated = declare_metadata(doc, d["id"], "Observed life", values)
    assert all(a["settings"]["unit"] == "days" for a in updated["analyses"])
    assert doc["datasets"][0] == original["datasets"][0]
    out, copied = duplicate_dataset(updated, d["id"])
    assert copied != d["id"] and out["datasets"][-1]["metadata"]["unit"] == "days"
    out["datasets"][-1]["rows"][0]["Time"] = 1
    assert updated["datasets"][0]["rows"][0]["Time"] != 1
    new = start_analysis(updated, d["id"], "Third")["analyses"][-1]
    assert new["dataset_id"] == d["id"] and new["settings"]["unit"] == "days"


def test_dependencies_detect_data_changes_without_mutating_snapshots():
    doc = new_project("Lab", sample_data())
    d = doc["datasets"][0]
    a = doc["analyses"][0]
    run = {"id": "saved", "fingerprint": fingerprint(d["rows"], a["settings"])}
    a["last_run_id"] = "saved"
    assert dependencies(doc, d, [run])[0]["Result"] == "Up to date"
    d["rows"][0]["Time"] = None
    assert dependencies(doc, d, [run])[0]["Result"] == "Needs update"


@pytest.mark.parametrize("kind", ["life", "alt", "alt_dual", "repairable"])
def test_import_preserves_incomplete_rows_and_maps_meaning(kind):
    frame = pd.DataFrame(
        {
            "id": ["001", "002"],
            "age": ["10", ""],
            "state": ["Failure", "End"] if kind == "repairable" else ["1", "0"],
            "temp": ["100", "80"],
            "rh": ["85", "60"],
        }
    )
    mapping = {
        "Time": "age",
        "Status": "state",
        "System": "id",
        "Stress": "temp",
        "Stress2": "rh",
        "Count": None,
    }
    result = mapped_import(frame, kind, mapping)
    assert result.iloc[0].Time == 10 and pd.isna(result.iloc[1].Time)
    if kind == "repairable":
        assert result.System.tolist() == ["001", "002"]
    else:
        assert result.Status.tolist() == ["Failed", "Censored"] and result.Count.tolist() == [
            1.0,
            1.0,
        ]
    with pytest.raises(ValueError, match="only one"):
        mapped_import(frame, kind, {"Time": "age", "Status": "age"})


def test_edit_rows_supports_partial_edits_additions_and_deletions():
    rows = [{"Time": 1, "Status": "Failed"}, {"Time": 2, "Status": "Censored"}]
    assert edit_rows(
        rows, {"edited_rows": {0: {"Time": None}}, "deleted_rows": [1], "added_rows": [{"Time": 3}]}
    ) == [{"Time": None, "Status": "Failed"}, {"Time": 3.0, "Status": None}]


def test_ui_shared_data_edit_import_export_and_analysis_handoff():
    app = analysis_app(timeout=90)
    original = deepcopy(app.session_state.project_doc)
    run_id = original["analyses"][0]["last_run_id"]
    dataset_settings(app)
    by_label(app.text_input, "Dataset name").set_value("Bearings")
    by_label(app.selectbox, "Dataset time unit").set_value("days")
    by_label(app.button, "Save dataset details").click().run()
    assert not app.exception and not app.error
    by_label(app.text_area, "Paste dataset CSV").set_value(
        "Time,Status,Count\n10,Failed,1\n20,Failed,1\n30,Failed,1\n40,Censored,1"
    ).run()
    by_label(app.button, "Import into dataset").click().run()
    assert not app.exception and not app.error
    key = (
        "dataset_"
        + app.session_state.project_doc["id"]
        + "_"
        + app.session_state.project_doc["datasets"][0]["id"]
        + "_"
        + str(app.session_state.project_version)
        + "_rows"
    )
    import json

    editor = next(x for x in app.dataframe if x.proto.id.endswith(key))
    payload = app._tree.get_widget_states()
    payload.widgets.add(
        id=editor.proto.id,
        string_value=json.dumps(
            {
                "edited_rows": {"0": {"Time": None}},
                "added_rows": [{"Time": 50.0, "Status": "Failed", "Count": 1}],
                "deleted_rows": [],
            }
        ),
    )
    app._run(payload)
    assert not app.exception and not app.error
    store = ProjectStore(app.session_state.project_path)
    saved = store.load()[0]
    assert saved["datasets"][0]["rows"][0]["Time"] is None
    assert len(saved["datasets"][0]["rows"]) == 5
    assert store.get_run(run_id)["data"] == original["datasets"][0]["rows"]
    assert any("Needs update" in df.value.astype(str).to_string() for df in app.dataframe)
    project_page(app, "Project Settings")
    by_label(app.button, "Prepare project ZIP").click().run()
    archive = ProjectStore(import_project_archive(app.session_state.project_export)).load()[0]
    assert archive["datasets"] == saved["datasets"]
    dataset_settings(app)
    by_label(app.button, "Start Life data analysis").click().run()
    assert not app.exception
    assert by_label(app.selectbox, "Time unit").value == "days"
    assert by_label(app.selectbox, "Time unit").disabled
    assert pd.isna(app.session_state.data.iloc[0].Time)
    dataset_settings(app)
    assert store.load()[0]["datasets"][0]["rows"] == saved["datasets"][0]["rows"]


def test_ui_create_dual_stress_dataset_and_duplicate():
    app = analysis_app(timeout=90)
    dataset_settings(app)
    by_label(app.text_input, "New dataset name").set_value("Heat and humidity")
    by_label(app.selectbox, "Data type").set_value("alt_dual")
    by_label(app.button, "Create dataset").click().run()
    assert not app.exception
    by_label(app.selectbox, "Stress 2 units").set_value(("Humidity", "%RH"))
    by_label(app.text_input, "Stress 2 meaning").set_value("Humidity")
    by_label(app.button, "Save dataset details").click().run()
    assert not app.exception and not app.error
    by_label(app.button, "Duplicate dataset").click().run()
    assert app.session_state.project_doc["datasets"][-1]["metadata"]["stress_unit2"] == "%RH"
    by_label(app.button, "Start ALT · two stresses analysis").click().run()
    assert not app.exception
    assert app.session_state.p_stress_unit2 == "%RH"
    assert app.session_state.project_doc["analyses"][-1]["workspace"] == "alt_dual"


def test_profile_editing_stays_in_mission_workspace():
    app = analysis_app(timeout=90)
    by_label(app.button, "Apply a mission profile").click().run()
    by_label(app.text_input, "Profile name").set_value("Field use").run()
    by_label(app.selectbox, "Column type").set_value("Temperature").run()
    by_label(app.button, "Add column").click().run()
    profile = deepcopy(app.session_state.p_profile)
    assert profile["channels"][0]["type"] == "Temperature"
    project_page(app, "Overview")
    assert {x.label for x in app.text_input} == {"Search project work"}
    assert any("Field use" in df.value.astype(str).to_string() for df in app.dataframe)
    by_label(app.button, "Return to analysis").click().run()
    assert app.session_state.p_profile == profile
    by_label(app.button, "Duplicate profile").click().run()
    assert app.session_state.p_profile["id"] != profile["id"]
    assert not app.exception and not app.error


def editor_event(app, prefix, changes):
    import json

    editor = next(x for x in app.dataframe if prefix in x.proto.id and x.proto.id.endswith("_rows"))
    payload = app._tree.get_widget_states()
    payload.widgets.add(id=editor.proto.id, string_value=json.dumps(changes))
    app._run(payload)


def test_conflicting_dataset_edit_keeps_recoverable_local_draft():
    first = analysis_app(timeout=90)
    project_page(first, "Project Settings")
    second = analysis_app(timeout=90)
    dataset_settings(second)
    by_label(first.text_input, "Project name").set_value("Newer project").run()
    editor_event(
        second,
        "dataset_",
        {"edited_rows": {"0": {"Time": 987.0}}, "added_rows": [], "deleted_rows": []},
    )
    assert not second.exception
    assert any("another session" in e.value for e in second.error)
    assert second.session_state.project_doc["datasets"][0]["rows"][0]["Time"] == 987.0
    by_label(second.button, "Return to analysis").click().run()
    assert not second.exception
    assert second.session_state.project_doc["datasets"][0]["rows"][0]["Time"] == 987.0
    saved = ProjectStore(first.session_state.project_path).load()[0]
    assert saved["name"] == "Newer project" and saved["datasets"][0]["rows"][0]["Time"] != 987.0


def test_managed_units_survive_alt_mode_changes_and_inactive_consumers():
    from alt import alt_example
    from data_assets import metadata_from_settings
    from projects import change_alt_mode

    doc = new_project("ALT", alt_example(), "alt")
    a = doc["analyses"][0]
    d = doc["datasets"][0]
    doc = declare_metadata(doc, d["id"], d["name"], metadata_from_settings("alt", a["settings"]))
    a = doc["analyses"][0]
    change_alt_mode(doc, a, "alt_dual")
    target = next(x for x in doc["datasets"] if x["id"] == a["dataset_id"])
    assert target["metadata"]["stress_unit2"] == "%RH"
    values = deepcopy(doc["datasets"][0]["metadata"])
    values["unit"] = "days"
    updated = declare_metadata(doc, d["id"], d["name"], values)
    assert updated["analyses"][0]["alt_modes"]["alt"]["settings"]["unit"] == "days"
    change_alt_mode(updated, updated["analyses"][0], "alt")
    assert updated["analyses"][0]["settings"]["unit"] == "days"
