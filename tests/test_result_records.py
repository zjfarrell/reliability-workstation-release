import io
import subprocess
from copy import deepcopy
from importlib.metadata import PackageNotFoundError
from types import SimpleNamespace

import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, dataset_settings

from analysis import fit_models, sample_data
from example_project import snapshot
from mission_workspace import calculate, source_from_run
from model_library import reference
from projects import ProjectStore, fingerprint, import_project_archive, new_project
from report_builder import report_context
from reports import build_report
from result_records import attach_evidence, build_provenance, evidence, record_tables, save_evidence
from snapshots import pack, unpack


def saved_example():
    doc = new_project("Evidence", sample_data())
    a = doc["analyses"][0]
    a["settings"]["models"] = ["Exponential"]
    a["view"]["selected"] = "Exponential"
    run = snapshot(doc, a, fit_models(sample_data(), ["Exponential"]))
    a.update(last_run_id=run["id"])
    return doc, run


def test_build_records_preserve_unknown_and_original_build_on_reopen(monkeypatch):
    result = fit_models(sample_data(), ["Exponential"])
    payload = pack(result)
    record = payload["build_provenance"]
    assert record["application_version"] == "0.1.0"
    assert record["packages"]["reliability"] == "0.9.0"
    assert len(record["source_sha256"]) == len(record["lock_sha256"]) == 64
    monkeypatch.setattr("result_records.build_provenance", lambda: {"status": "new build"})
    assert pack(unpack(payload)) == payload
    assert pack(result) == payload
    legacy = deepcopy(payload)
    legacy.pop("build_provenance")
    assert pack(unpack(legacy))["build_provenance"] == {"status": "Unspecified"}
    fresh = fit_models(sample_data(), ["Exponential"])
    assert pack(fresh)["build_provenance"] == {"status": "new build"}


def test_build_record_missing_git_missing_packages_and_source_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "result_records.version", lambda name: (_ for _ in ()).throw(PackageNotFoundError(name))
    )
    empty = build_provenance(tmp_path)
    assert (
        empty["revision"] == empty["source_sha256"] == empty["application_version"] == "Unspecified"
    )
    assert set(empty["packages"].values()) == {"Unspecified"}
    (tmp_path / "module.py").write_text("first")
    first = build_provenance(tmp_path)
    (tmp_path / "module.py").write_text("second")
    second = build_provenance(tmp_path)
    assert first["source_sha256"] != second["source_sha256"]
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr("result_records.shutil.which", lambda name: "/usr/bin/git")
    monkeypatch.setattr(
        "result_records.subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired("git", 5)),
    )
    assert build_provenance(tmp_path)["revision"] == "Unspecified"
    monkeypatch.setattr(
        "result_records.subprocess.run",
        lambda args, **kw: SimpleNamespace(stdout="abc\n" if "rev-parse" in args else ""),
    )
    clean = build_provenance(tmp_path)
    assert clean["revision"] == "abc" and clean["working_tree_changed"] is False


def test_evidence_attachment_is_immutable_and_survives_archive_and_downstream(tmp_path):
    doc, original = saved_example()
    d, a = doc["datasets"][0], doc["analyses"][0]
    record = {
        "origin": "Test",
        "reference": " TR-27 rev C <script> ",
        "population": "Lot 4",
        "failure_criterion": "Flow below 80%",
        "stopping": "Right censored at shutdown",
        "conditions": "Bench operation only",
    }
    changed = save_evidence(doc, d["id"], record)
    assert evidence(doc["datasets"][0])["origin"] == "Unspecified"
    assert changed["analyses"] == doc["analyses"]
    annotated, run = attach_evidence(changed, d["id"], a["id"], "life", original)
    assert run["result"] == original["result"]
    assert run["fingerprint"] == original["fingerprint"]
    assert run["evidence_parent_run_id"] == original["id"]
    assert run["engineering_evidence"]["reference"] == "TR-27 rev C <script>"
    ref = reference(run, "Exponential")
    source = source_from_run(run, "Exponential")
    assert (
        ref["engineering_evidence"] == source["engineering_evidence"] == run["engineering_evidence"]
    )
    assert ref["evidence_recorded_at"] == source["evidence_recorded_at"] == run["created_at"]
    assert source["evidence_parent_run_id"] == original["id"]
    assert (
        ref["build_provenance"] == source["build_provenance"] == run["result"]["build_provenance"]
    )
    # Descriptions nested in sources never invalidate numerical caches.
    settings = {"source": source, "list": [ref]}
    before = fingerprint([], settings)
    source["engineering_evidence"]["reference"] = "Later description"
    source["build_provenance"]["revision"] = "Later build"
    assert fingerprint([], settings) == before
    assert ref["engineering_evidence"]["reference"] == "TR-27 rev C <script>"
    source["payload"]["fits"]["Exponential"]["parameters"]["Lambda"] *= 2
    assert fingerprint([], settings) != before
    store = ProjectStore(tmp_path / "original")
    v, _ = store.save(doc, 0, run=original)
    store.save(annotated, v, run=run)
    restored = ProjectStore(import_project_archive(store.export(), root=tmp_path / "import"))
    assert restored.load()[0] == annotated
    assert restored.get_run(original["id"]) == original
    assert restored.get_run(run["id"]) == run
    notices = report_context(changed, [original], [original])[original["id"]]["notices"]
    assert any("evidence changed" in n for n in notices)
    assert not any("inputs changed" in n for n in notices)
    html, pdf = build_report("Project", [run], "Evidence report", "")
    assert b"TR-27 rev C &lt;script&gt;" in html
    assert b"<script>" not in html
    text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    assert "TR-27 rev C" in text and "Flow below 80%" in text and "software record" in text


def test_mission_reports_keep_pinned_evidence_without_source_lookup():
    _doc, run = saved_example()
    run["engineering_evidence"] = {"origin": "Supplier", "reference": "SUP-4 revision B"}
    from mission_workspace import SETTINGS, new_profile

    settings = {
        **deepcopy(SETTINGS),
        "mission_source": source_from_run(run, "Exponential"),
        "profile": new_profile(name="Operation"),
    }
    result = calculate(settings)
    payload = pack(result)
    pd.testing.assert_frame_equal(unpack(payload).comparison, result.comparison)
    mission = {**run, "workspace": "mission", "settings": settings, "result": payload}
    rows = list(record_tables(mission))
    assert any(("Origin", "Supplier") in values for _, values in rows)
    run["engineering_evidence"]["reference"] = "Changed later"
    html, _ = build_report("Project", [mission], "Mission", "")
    assert b"SUP-4 revision B" in html and b"Changed later" not in html


def test_evidence_rejects_invalid_records_and_changed_inputs():
    doc, run = saved_example()
    d, a = doc["datasets"][0], doc["analyses"][0]
    for values in (
        {"origin": "unknown"},
        {"origin": "Test", "reference": 10},
        {"origin": "Test", "reference": "x" * 2001},
    ):
        with pytest.raises(ValueError):
            save_evidence(doc, d["id"], values)
    d["rows"][0]["Time"] += 1
    with pytest.raises(ValueError, match="inputs changed"):
        attach_evidence(doc, d["id"], a["id"], "life", run)
    assert evidence({})["origin"] == "Unspecified"


def test_ui_evidence_save_attach_and_reopen_do_not_fit(monkeypatch):
    app = analysis_app(timeout=90)
    store = ProjectStore(app.session_state.project_path)
    original = store.runs()[0]
    count = len(store.runs())
    monkeypatch.setattr(
        "analysis.fit_models",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Unexpected refit")),
    )
    dataset_settings(app)
    by_label(app.selectbox, "Evidence origin").set_value("Field")
    by_label(app.text_area, "Source / reference and revision").set_value("Fleet log rev 2")
    by_label(app.button, "Save dataset evidence").click().run()
    assert not app.exception and not app.error
    assert len(store.runs()) == count
    assert any("Evidence changed" in df.value.astype(str).to_string() for df in app.dataframe)
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception and not app.error
    assert len(store.runs()) == count
    dataset_settings(app)
    next(b for b in app.button if b.label.startswith("Attach evidence ·")).click().run()
    assert not app.exception and not app.error
    assert len(store.runs()) == count + 1
    updated = store.get_run(app.session_state.project_doc["analyses"][0]["last_run_id"])
    assert updated["result"] == original["result"]
    assert updated["engineering_evidence"]["origin"] == "Field"
    assert store.get_run(original["id"]) == original
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception and not app.error
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert len(store.runs()) == count + 1
    by_label(reopened.number_input, "Estimate survival at (hours)").set_value(800).run()
    assert not reopened.exception and not reopened.error
    viewed = store.get_run(reopened.session_state.project_doc["analyses"][0]["last_run_id"])
    assert viewed["engineering_evidence"] == updated["engineering_evidence"]
    assert viewed["evidence_recorded_at"] == updated["evidence_recorded_at"]
    assert viewed["evidence_parent_run_id"] == original["id"]
