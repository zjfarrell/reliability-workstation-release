import io
import json
import zipfile
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, new_analysis_page, open_project_analysis, project_page

from analysis import fit_models, fitted_survival_bounds, sample_data
from models import DEFAULT_MODELS as MODELS
from projects import ProjectStore, SaveConflict, import_project_archive, new_project
from reports import build_report
from snapshots import pack, unpack


def test_autosave_is_deduplicated_recoverable_and_concurrency_safe(tmp_path):
    store = ProjectStore(tmp_path / "project")
    doc = new_project("Lab", sample_data())
    v1, _ = store.save(doc, 0)
    assert store.save(doc, v1)[0] == v1
    changed = deepcopy(doc)
    changed["datasets"][0]["rows"][0]["Time"] = None
    v2, _ = store.save(changed, v1)
    assert store.load()[0]["datasets"][0]["rows"][0]["Time"] is None
    assert store.load(v1)[0] == doc
    with pytest.raises(SaveConflict):
        store.save(doc, v1)
    assert store.load()[1] == v2
    restored, _ = store.save(doc, v2)
    assert restored > v2
    assert len(store.history()) == 3


def test_result_json_roundtrip_preserves_estimates_and_uncertainty():
    result = fit_models(sample_data(), list(MODELS))
    restored = unpack(json.loads(json.dumps(pack(result), allow_nan=False)))
    for name in MODELS:
        expected = fitted_survival_bounds(result.fits[name].distribution, [500, 1000, 2000], 0.95)
        actual = fitted_survival_bounds(restored.fits[name].distribution, [500, 1000, 2000], 0.95)
        np.testing.assert_allclose(actual, expected, rtol=1e-12)
        pd.testing.assert_frame_equal(restored.fits[name].results, result.fits[name].results)


def test_project_reopens_without_refitting_and_preserves_view(monkeypatch):
    app = analysis_app(timeout=45)
    by_label(app.selectbox, "Model to explore").select("Gamma").run()
    by_label(app.toggle, "Kaplan–Meier").set_value(True).run()
    by_label(app.number_input, "Estimate survival at (hours)").set_value(800).run()
    before = [m.value for m in app.metric]
    path = app.session_state.project_path
    count = len(ProjectStore(path).runs())
    monkeypatch.setattr(
        "analysis.fit_models",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Unexpected refit")),
    )
    reopened = analysis_app(timeout=45)
    assert not reopened.exception
    assert not reopened.error
    assert [m.value for m in reopened.metric] == before
    assert by_label(reopened.selectbox, "Model to explore").value == "Gamma"
    assert by_label(reopened.toggle, "Kaplan–Meier").value is True
    assert by_label(reopened.number_input, "Estimate survival at (hours)").value == 800
    assert len(ProjectStore(path).runs()) == count


def test_invalid_draft_survives_restart_and_keeps_successful_result():
    app = analysis_app(timeout=45)
    path = app.session_state.project_path
    run_id = app.session_state.project_doc["analyses"][0]["last_run_id"]
    app.session_state[f"editor_{app.session_state.revision}"] = {
        "edited_rows": {0: {"Time": -5}},
        "added_rows": [],
        "deleted_rows": [],
    }
    app.run()
    reopened = analysis_app(timeout=45)
    assert not reopened.exception
    assert any("greater than zero" in e.value for e in reopened.error)
    assert len(reopened.metric) == 0
    saved = ProjectStore(path).get_run(run_id)
    assert saved["data"][0]["Time"] == 230
    assert reopened.session_state.project_doc["datasets"][0]["rows"][0]["Time"] == -5


def test_new_projects_and_multiple_analyses_are_isolated():
    app = analysis_app(timeout=45)
    first_path = app.session_state.project_path
    first_analysis = app.session_state.project_doc["active_analysis"]
    new_analysis_page(app)
    by_label(app.text_input, "New analysis name").set_value("Alternative model")
    # Use the existing dataset for the second analysis.
    dataset_id = app.session_state.project_doc["datasets"][0]["id"]
    by_label(app.selectbox, "Dataset").select(dataset_id)
    by_label(app.button, "Create analysis").click().run()
    assert not app.exception
    assert len(app.session_state.project_doc["analyses"]) == 2
    assert len(app.metric) == 0
    by_label(app.button, "Run analysis →").click().run()
    assert len(app.metric) == 3
    project_page(app, "Project Settings")
    by_label(app.text_input, "New project name").set_value("Second project")
    by_label(app.button, "Create project").click().run()
    assert not app.exception
    assert app.session_state.project_path != first_path
    assert app.session_state.data.empty
    assert app.session_state.project_doc["analyses"] == []
    assert app.session_state.project_doc["parts"] == []
    assert app.session_state.project_doc["systems"] == []
    by_label(app.selectbox, "Project").select(first_path).run()
    assert not app.exception
    assert len(app.session_state.project_doc["analyses"]) == 2
    open_project_analysis(app, first_analysis)
    assert not app.exception
    assert app.metric[0].value == "66.0%"


def test_reports_and_portable_export_use_immutable_runs(tmp_path):
    app = analysis_app(timeout=45)
    path = app.session_state.project_path
    store = ProjectStore(path)
    run = store.runs()[0]
    html, pdf = build_report(
        "Lab <script>", [run], "Report <b>", "Notes <script>alert(1)</script>", include_data=True
    )
    assert b"&lt;script&gt;" in html
    assert b"<script>alert" not in html
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert run["id"] in text
    assert "65.96%" in text
    assert "source data" in text
    report_id = store.save_report("Report", [run["id"]], html, pdf)
    doc, version, _ = store.load()
    doc["datasets"][0]["rows"][0]["Time"] = 99999
    store.save(doc, version)
    assert store.get_report(report_id) == (html, pdf)
    exported = store.export()
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        restored_path = tmp_path / "restored"
        restored_path.mkdir()
        (restored_path / "project.sqlite3").write_bytes(archive.read("project.sqlite3"))
    reopened = ProjectStore(restored_path)
    assert reopened.load()[0] == doc
    assert reopened.get_run(run["id"])["data"][0]["Time"] == 230
    assert reopened.get_report(report_id)[1] == pdf


def test_report_generation_from_app_is_saved_to_disk():
    app = analysis_app(timeout=60)
    project_page(app, "Reports")
    by_label(app.button, "Generate report").click().run()
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception
    assert not app.error
    assert len(ProjectStore(app.session_state.project_path).reports()) == 1


def test_restore_autosave_creates_a_new_version():
    app = analysis_app(timeout=45)
    original_version = app.session_state.project_version
    project_page(app, "Project Settings")
    by_label(app.text_input, "Project name").set_value("Renamed project").run()
    by_label(app.selectbox, "Saved version").select(original_version).run()
    by_label(app.button, "Restore version").click().run()
    assert not app.exception
    assert app.session_state.project_doc["name"] == "My first project"
    assert app.session_state.project_version > original_version


def test_import_zip_preserves_history_and_never_extracts_other_paths(tmp_path):
    store = ProjectStore(tmp_path / "source")
    doc = new_project("Imported lab", sample_data())
    store.save(doc, 0)
    bundle = io.BytesIO(store.export())
    with zipfile.ZipFile(bundle, "a") as archive:
        archive.writestr("../../should-not-exist.txt", "unexpected")
    path = import_project_archive(bundle.getvalue())
    restored = ProjectStore(path)
    assert restored.load()[0] == doc
    assert restored.history() == store.history()
    assert not (tmp_path / "should-not-exist.txt").exists()
    assert not (path.parent / "should-not-exist.txt").exists()


def test_conflicting_sessions_do_not_overwrite_saved_changes():
    first = analysis_app(timeout=45)
    second = analysis_app(timeout=45)
    project_page(first, "Project Settings")
    project_page(second, "Project Settings")
    by_label(first.text_input, "Project name").set_value("Newer name").run()
    by_label(second.text_input, "Project name").set_value("Old session name").run()
    assert not second.exception
    assert any("another session" in item.value for item in second.error)
    assert ProjectStore(first.session_state.project_path).load()[0]["name"] == "Newer name"
    by_label(second.button, "Reload saved project").click().run()
    assert not second.error
    assert second.session_state.project_doc["name"] == "Newer name"


def test_shared_dataset_change_invalidates_other_analysis():
    app = analysis_app(timeout=45)
    original = app.session_state.project_doc["active_analysis"]
    new_analysis_page(app)
    by_label(app.text_input, "New analysis name").set_value("Second fit")
    by_label(app.selectbox, "Dataset").select(app.session_state.project_doc["datasets"][0]["id"])
    by_label(app.button, "Create analysis").click().run()
    revision = app.session_state.revision
    app.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"Time": 555}},
        "added_rows": [],
        "deleted_rows": [],
    }
    app.run()
    # AppTest needs the persisted browser editor payload on subsequent events.
    app.session_state[f"editor_{revision}"] = {
        "edited_rows": {0: {"Time": 555}},
        "added_rows": [],
        "deleted_rows": [],
    }
    by_label(app.selectbox, "Analysis").select(original).run()
    assert not app.exception
    assert app.session_state.data.iloc[0].Time == 555
    assert len(app.metric) == 0
    assert any("settings have changed" in item.value for item in app.info)
