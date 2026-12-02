"""A completed background fit may only replace the matching, saved inputs."""

import time
from pathlib import Path

import pytest
from test_app import analysis_app, by_label

from fit_jobs import Job, scope_key
from fit_worker import calculate
from projects import ProjectStore, frame_rows
from result_records import evidence_record


def current_scope(app):
    return scope_key(
        str(Path(app.session_state.project_path).resolve()),
        app.session_state.project_doc["active_analysis"],
        "life",
        "local",
    )


def add_job(app, jobs, *, state="running", fingerprint=None):
    scope = current_scope(app)
    job = Job(
        "test-job",
        scope,
        fingerprint or app.session_state.analysis_key,
        state,
        time.time(),
        2,
        model="Weibull",
    )
    jobs.jobs[scope] = job
    return job


def test_cancel_keeps_the_previous_result_and_saved_run(immediate_fit_transport):
    app = analysis_app()
    before = app.session_state.project_doc["analyses"][0]["last_run_id"]
    metrics = [m.value for m in app.metric]
    job = add_job(app, immediate_fit_transport)
    app.run()
    assert any("previous completed" in note.value for note in app.info)
    assert [m.value for m in app.metric] == metrics
    by_label(app.button, "Cancel analysis").click().run()
    assert not app.exception
    assert immediate_fit_transport.jobs[job.scope].state == "cancelled"
    assert any("cancelled" in w.value for w in app.warning)
    assert app.session_state.project_doc["analyses"][0]["last_run_id"] == before


def test_pending_fit_can_be_cancelled_after_inputs_become_invalid(immediate_fit_transport):
    app = analysis_app()
    add_job(app, immediate_fit_transport)
    by_label(app.multiselect, "Distributions to fit").set_value([]).run()
    assert by_label(app.button, "Cancel analysis")
    by_label(app.button, "Cancel analysis").click().run()
    assert not app.exception


def test_completed_old_inputs_never_replace_current_results(immediate_fit_transport):
    app = analysis_app()
    before = app.session_state.project_doc["analyses"][0]["last_run_id"]
    add_job(app, immediate_fit_transport, state="succeeded", fingerprint="different")
    app.run()
    assert any("earlier data or settings" in warning.value for warning in app.warning)
    assert app.session_state.project_doc["analyses"][0]["last_run_id"] == before
    assert immediate_fit_transport.outputs == {}


def test_reconnect_applies_matching_result_with_original_evidence(immediate_fit_transport):
    app = analysis_app()
    analysis = app.session_state.project_doc["analyses"][0]
    original = analysis["last_run_id"]
    job = add_job(app, immediate_fit_transport, state="succeeded")
    record = evidence_record(
        {
            "engineering_evidence": {"origin": "Test", "reference": "Original evidence"},
            "evidence_recorded_at": "2026-10-04T00:00:00+00:00",
        }
    )
    immediate_fit_transport.outputs[job.id] = calculate(
        {
            "id": job.id,
            "workspace": "life",
            "rows": frame_rows(app.session_state.data),
            "settings": analysis["settings"],
            "evidence": record,
        },
        lambda *_: None,
    )
    # A fresh Streamlit session has no in-memory result from the worker.
    reopened = analysis_app()
    assert not reopened.exception
    assert immediate_fit_transport.jobs[job.scope].state == "applied"
    saved = reopened.session_state.project_doc["analyses"][0]["last_run_id"]
    assert saved != original
    store = ProjectStore(reopened.session_state.project_path)
    assert store.get_run(saved)["engineering_evidence"]["reference"] == "Original evidence"
    assert store.get_run(saved)["evidence_recorded_at"] == record["evidence_recorded_at"]
    reopened.run()
    assert reopened.session_state.project_doc["analyses"][0]["last_run_id"] == saved


@pytest.mark.parametrize("state", ["timed_out", "failed", "interrupted"])
def test_terminal_status_preserves_saved_results(immediate_fit_transport, state):
    app = analysis_app()
    before = [m.value for m in app.metric]
    job = add_job(app, immediate_fit_transport, state=state)
    job.message = "Run interrupted; try again."
    app.run()
    assert not app.exception
    assert [m.value for m in app.metric] == before
    assert any("interrupted" in w.value for w in [*app.warning, *app.error])


def test_each_poll_checks_access_before_reading_job(monkeypatch):
    import fit_jobs_ui

    called = []

    def deny():
        raise PermissionError("Access revoked")

    monkeypatch.setattr("fit_jobs_ui.projects.store", deny)
    monkeypatch.setattr("fit_jobs_ui.service", lambda *_: called.append(True))
    with pytest.raises(PermissionError, match="revoked"):
        fit_jobs_ui.context()
    assert not called


def test_rejected_duplicate_start_keeps_cancellation_available(
    immediate_fit_transport, monkeypatch
):
    app = analysis_app()
    add_job(app, immediate_fit_transport)

    def reject(*args):
        raise ValueError("This analysis is already running.")

    monkeypatch.setattr(immediate_fit_transport, "submit", reject)
    by_label(app.button, "Run analysis →").click().run()
    assert any("already running" in e.value for e in app.error)
    assert by_label(app.button, "Cancel analysis")


def test_unsaved_inputs_do_not_start_a_worker(immediate_fit_transport, monkeypatch):
    import streamlit as st

    app = analysis_app()

    def cannot_save(*args, **kwargs):
        st.session_state.save_error = "Storage unavailable"
        return False

    monkeypatch.setattr("project_ui.persist", cannot_save)
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception
    assert any("Save or recover" in e.value for e in app.error)
    assert not immediate_fit_transport.jobs
