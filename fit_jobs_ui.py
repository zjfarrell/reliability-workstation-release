"""Responsive fit controls; every refresh rechecks project authorization."""

from __future__ import annotations

from typing import Any

import streamlit as st

import project_ui as projects
from fit_jobs import scope_key, service
from projects import now, project_root
from result_records import evidence_record
from server_access import server_mode
from server_ui import current_actor
from snapshots import unpack


def context():
    store = projects.store()  # Checks current project membership in server mode.
    actor = current_actor().key if server_mode() else "local"
    active = projects.active()
    if active is None:
        raise ValueError("Open an analysis before running a calculation.")
    scope = scope_key(str(store.directory.resolve()), active["id"], projects.workspace(), actor)
    return service(project_root()), scope


@st.fragment(run_every=0.5)
def progress_panel(scope: str, job_id: str) -> None:
    manager, current = context()
    if current != scope:
        return
    job = manager.status(scope)
    if job is None or job.id != job_id or job.state != "running":
        st.rerun()
    st.progress(
        job.completed / job.total,
        text=f"Fitting {job.model} · {job.completed} of {job.total} models checked",
    )
    st.caption(
        "You can leave this page and return to the analysis. Saved results remain available. Runs stop after 10 minutes."
    )
    if st.button("Cancel analysis", key="cancel_fit_" + job.id):
        manager.cancel(scope, job.id)
        st.rerun()


def render_fit(workspace: str, rows: list, settings: dict, fingerprint: str, start: bool) -> bool:
    """Return whether the current inputs have a running calculation."""
    try:
        manager, scope = context()
        if start:
            if st.session_state.get("save_error"):
                st.error("Save or recover your draft before starting the analysis.")
            else:
                try:
                    manager.submit(
                        scope,
                        fingerprint,
                        {
                            "workspace": workspace,
                            "rows": rows,
                            "settings": settings,
                            "evidence": evidence_record(
                                {**projects.dataset(), "evidence_recorded_at": now()}
                            ),
                        },
                    )
                except (OSError, ValueError) as exc:
                    st.error(f"Could not start the analysis: {exc}")
        job = manager.status(scope)
        if job is None or job.state == "applied":
            return False
        if job.state == "running":
            if st.session_state.get("analysis_key") == fingerprint:
                st.info(
                    "A new calculation is running. The results below are from the previous completed run."
                )
            progress_panel(scope, job.id)
            return job.fingerprint == fingerprint
        if job.state == "succeeded":
            if job.fingerprint != fingerprint:
                st.warning(
                    "The completed run used earlier data or settings. It has not replaced your current results. Restore those inputs to use it, or run the current analysis."
                )
            elif getattr(st.session_state.get("result"), "fit_job_id", None) != job.id:
                output = manager.result(scope, job.id)
                result = unpack(output["result"])
                result.fit_job_id = job.id
                result.fit_job_scope = scope
                result.fit_evidence = output["evidence"]
                st.session_state.result = result
                st.session_state.analysis_key = job.fingerprint
        elif job.state == "failed":
            st.error(job.message)
        else:
            st.warning(job.message)
    except (OSError, ValueError) as exc:
        st.error(f"Could not manage the analysis: {exc}")
    return False


def acknowledge(result: Any) -> None:
    job_id = getattr(result, "fit_job_id", None)
    if job_id:
        manager, scope = context()
        if scope == result.fit_job_scope:
            try:
                manager.acknowledge(scope, job_id)
            except OSError:
                st.warning(
                    "The result is saved, but the temporary run record could not be cleared."
                )
