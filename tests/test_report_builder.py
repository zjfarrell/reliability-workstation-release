import io
from copy import deepcopy

from pypdf import PdfReader
from test_app import analysis_app, by_label, project_page
from test_model_library import saved

from analysis import sample_data
from data_assets import analysis_fingerprint
from model_library import create_maintenance, reference
from projects import ProjectStore, new_project
from report_builder import move_run, report_context
from reports import build_report, report_sections


def test_report_context_follows_pinned_model_and_changed_source():
    doc = new_project("Lab", sample_data())
    source = saved(doc)
    source["fingerprint"] = analysis_fingerprint(doc["datasets"][0], doc["analyses"][0]["settings"])
    doc["analyses"][0]["last_run_id"] = source["id"]
    doc = create_maintenance(doc, reference(source, "Weibull", doc["id"]))
    analysis = doc["analyses"][-1]
    target = {
        **deepcopy(source),
        "id": "maintenance",
        "analysis_id": analysis["id"],
        "analysis_name": analysis["name"],
        "settings": deepcopy(analysis["settings"]),
        "result": {"workspace": "maintenance"},
    }
    analysis["last_run_id"] = target["id"]
    from projects import fingerprint

    target["fingerprint"] = fingerprint([], analysis["settings"])
    context = report_context(doc, [target], [target, source])[target["id"]]
    assert not context["notices"]
    assert any(
        t["Relationship"] == "Pinned model"
        and t["Saved run / asset ID"] == source["id"]
        and t["Model / version"] == "Weibull 2P"
        for t in context["trace"]
    )
    doc["datasets"][0]["rows"][0]["Time"] += 5
    notices = report_context(doc, [target], [target, source])[target["id"]]["notices"]
    assert any("inputs changed" in n for n in notices)
    assert source["data"][0]["Time"] != doc["datasets"][0]["rows"][0]["Time"]


def test_report_context_marks_new_profile_and_missing_analysis():
    from mission_workspace import new_profile

    doc = new_project("Lab", sample_data())
    run = saved(doc)
    profile = new_profile()
    run["settings"]["profile"] = deepcopy(profile)
    profile["revision"] += 1
    doc["profiles"] = [profile]
    doc["analyses"] = []
    ctx = report_context(doc, [run], [run])[run["id"]]
    assert any("source analysis is unavailable" in n for n in ctx["notices"])
    assert any("newer profile version" in n for n in ctx["notices"])
    assert any(
        t["Model / version"] == "Version " + str(profile["revision"] - 1) for t in ctx["trace"]
    )


def test_outline_and_content_are_shared_by_pdf_and_html():
    app = analysis_app(timeout=60)
    store = ProjectStore(app.session_state.project_path)
    first = store.runs()[0]
    second = {**deepcopy(first), "id": "second", "analysis_name": "Second analysis"}
    first["analysis_name"] = "First analysis"
    options = {r["id"]: {"chart": False, "tables": []} for r in [first, second]}
    html, pdf = build_report(
        "Lab",
        [second, first],
        executive={"Purpose": "Check <script> & compare", "Conclusions": "Decision pending"},
        section_options=options,
        context={first["id"]: {"notices": ["Inputs changed"], "trace": [{"Run": first["id"]}]}},
        checked_at="2026-09-25",
    )
    body = html.decode()
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert body.index("Second analysis") < body.index("First analysis")
    assert text.index("Second analysis") < text.index("First analysis")
    assert "Check &lt;script&gt; &amp; compare" in body and "<script>" not in body
    assert "Check <script> & compare" in text
    assert "<img " not in body
    for label, _ in report_sections(first)[2]:
        assert "<h3>" + label + "</h3>" not in body
    for expected in [
        "Executive summary",
        "Decision pending",
        "Inputs changed",
        "Source traceability",
        first["id"],
        "2026-09-25",
    ]:
        assert expected in body and expected in text
    assert move_run(["a", "b", "c"], "b", -1) == ["b", "a", "c"]
    assert move_run(["a", "b", "c"], "c", 1) == ["a", "b", "c"]


def test_preview_is_unsaved_then_saves_exact_bytes_and_invalidates_on_edit(monkeypatch):
    app = analysis_app(timeout=60)
    store = ProjectStore(app.session_state.project_path)
    project_page(app, "Reports")
    by_label(app.text_area, "Purpose").set_value("Qualify the bearing").run()
    by_label(app.checkbox, "Include chart").uncheck().run()
    by_label(app.multiselect, "Included tables").set_value([]).run()
    by_label(app.button, "Preview report").click().run()
    assert not app.exception and not app.error and not store.reports()
    key = "compose_" + app.session_state.project_doc["id"] + "_preview"
    preview = deepcopy(app.session_state[key])
    by_label(app.button, "Save preview").click().run()
    assert not app.exception and len(store.reports()) == 1
    assert store.get_report(store.reports()[0][0]) == (preview["html"], preview["pdf"])
    by_label(app.text_area, "Conclusions").set_value("New conclusion").run()
    assert any("Preview again" in i.value for i in app.info)
    assert not any(b.label == "Save preview" for b in app.button)
    assert store.get_report(store.reports()[0][0]) == (preview["html"], preview["pdf"])
    reopened = analysis_app(timeout=60)
    project_page(reopened, "Reports")
    assert by_label(reopened.text_area, "Purpose").value == "Qualify the bearing"
    assert by_label(reopened.text_area, "Conclusions").value == "New conclusion"
    assert not by_label(reopened.checkbox, "Include chart").value
    assert by_label(reopened.multiselect, "Included tables").value == []
    assert not reopened.exception


def test_report_order_and_draft_restore_preserve_project_history():
    app = analysis_app(timeout=60)
    by_label(app.button, "Apply a mission profile").click().run()
    project_page(app, "Reports")
    before = list(by_label(app.multiselect, "Saved analyses").value)
    assert len(before) == 2
    by_label(app.button, "Move down").click().run()
    assert by_label(app.multiselect, "Saved analyses").value == list(reversed(before))
    version = app.session_state.project_version
    by_label(app.text_input, "Report title").set_value("Later draft").run()
    project_page(app, "Project Settings")
    by_label(app.selectbox, "Saved version").set_value(version).run()
    by_label(app.button, "Restore version").click().run()
    project_page(app, "Reports")
    assert by_label(app.text_input, "Report title").value == "Reliability report"
    assert by_label(app.multiselect, "Saved analyses").value == list(reversed(before))
    assert not app.exception and not app.error


def test_history_restore_does_not_label_an_older_result_as_newer():
    doc = new_project("Lab", sample_data())
    first = saved(doc)
    first["fingerprint"] = analysis_fingerprint(doc["datasets"][0], doc["analyses"][0]["settings"])
    later = {**deepcopy(first), "id": "later", "created_at": "2026-09-25T10:00:00+00:00"}
    doc["analyses"][0]["last_run_id"] = first["id"]
    assert not report_context(doc, [later], [first, later])["later"]["notices"]
    doc["analyses"][0]["last_run_id"] = "later"
    assert any(
        "newer saved result" in n
        for n in report_context(doc, [first], [first, later])[first["id"]]["notices"]
    )
