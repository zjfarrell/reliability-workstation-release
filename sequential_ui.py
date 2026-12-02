"""Ordered pass/fail sequential testing in the existing planning workspace."""

import io
import json
import zipfile

import pandas as pd
import streamlit as st

import project_ui as projects
from projects import fingerprint
from sequential_planning import (
    ASSUMPTIONS,
    MAX_SAMPLES,
    calculate_sequential,
    parse_outcomes,
    sequential_chart,
)
from snapshots import pack
from workflow_ui import section


def append_outcome(value):
    outcomes = parse_outcomes(st.session_state.p_seq_outcomes)
    if len(outcomes) < MAX_SAMPLES:
        st.session_state.p_seq_outcomes = ", ".join("F" if f else "P" for f in outcomes + [value])


def render_sequential(saved, tabs):
    state = st.session_state
    locked = bool(state.p_seq_outcomes.strip())
    state.p_selected = "Bernoulli SPRT"
    state.p_plot_view = "Sequential decision boundaries"
    plan_tab = tabs
    with plan_tab, section("Decision rule"):
        good_col, bad_col = st.columns(2)
        good_col.number_input(
            "Good reliability (%)",
            min_value=0.0001,
            max_value=99.9999,
            format="%.6g",
            key="p_seq_good",
            disabled=locked,
            help="Reliability level the test should usually accept.",
        )
        bad_col.number_input(
            "Bad reliability (%)",
            min_value=0.0001,
            max_value=99.9999,
            format="%.6g",
            key="p_seq_bad",
            disabled=locked,
            help="Lower reliability level the test should usually reject.",
        )
        with section("Error-risk targets"):
            reject_col, accept_col = st.columns(2)
            reject_col.number_input(
                "False rejection (%)",
                min_value=0.0001,
                max_value=49.9999,
                format="%.6g",
                key="p_seq_alpha",
                disabled=locked,
                help="Nominal chance of rejecting at the good reliability level (alpha).",
            )
            accept_col.number_input(
                "False acceptance (%)",
                min_value=0.0001,
                max_value=49.9999,
                format="%.6g",
                key="p_seq_beta",
                disabled=locked,
                help="Nominal chance of accepting at the bad reliability level (beta).",
            )
        st.number_input(
            "Chart range (units)",
            min_value=1,
            max_value=MAX_SAMPLES,
            step=10,
            key="p_seq_horizon",
            help="Display range only; this is not a stopping limit. Expands to include recorded outcomes.",
        )
        st.caption("Pass/fail · assess after each unit")
        if locked:
            st.caption("Plan locked while outcomes are recorded.")
    with plan_tab:
        with section("Operating life & acceptance criteria"):
            a, b = st.columns([2, 1])
            a.number_input(
                "Operating life",
                min_value=0.000001,
                max_value=1e12,
                format="%.8g",
                key="p_seq_mission",
                disabled=locked,
            )
            b.selectbox(
                "Time unit",
                ["hours", "cycles", "days", "months", "years", "missions"],
                key="p_seq_unit",
                disabled=locked,
            )
            st.text_input("Test conditions", key="p_seq_conditions", max_chars=200, disabled=locked)
            st.text_area("Pass criterion", key="p_seq_criterion", max_chars=1000, disabled=locked)
        st.text_area(
            "Outcomes in test order",
            key="p_seq_outcomes",
            height=100,
            max_chars=100000,
            placeholder="P, P, F, P, P",
            help="P/pass/0 = pass; F/fail/1 = failure. Separate completed outcomes with commas, spaces, or new lines. Preserve the predefined test order; incomplete units do not count.",
        )
    projects.sync_controls()
    projects.persist()
    current = projects.active()
    settings = dict(current["settings"])
    key = fingerprint([], settings)
    with plan_tab:
        try:
            if state.get("analysis_key") != key:
                state.result = calculate_sequential(settings)
                state.analysis_key = key
            result = state.result
            a, b, c = st.columns(3)
            a.metric("Decision", result.decision)
            b.metric("Units assessed", f"{result.tested:,}")
            c.metric("Failures assessed", f"{result.failures:,}")
            stopped = result.stop_at is not None or result.entered >= MAX_SAMPLES
            a, b, _ = st.columns([1, 1, 3])
            a.button(
                "Record pass", on_click=append_outcome, args=(0,), disabled=stopped, width="stretch"
            )
            b.button(
                "Record failure",
                on_click=append_outcome,
                args=(1,),
                disabled=stopped,
                width="stretch",
            )
            if result.decision == "Accept":
                st.success(f"Accept at unit {result.stop_at}: the acceptance boundary was reached.")
            elif result.decision == "Reject":
                st.error(f"Reject at unit {result.stop_at}: the rejection boundary was reached.")
            elif result.decision == "Continue":
                st.info("Continue testing. Neither decision boundary has been reached.")
            else:
                st.caption("Set the plan, then record completed outcomes in test order.")
            for notice in result.notices:
                st.warning(notice)
            chart_tab, table_tab = st.tabs(["Chart", "Thresholds & history"])
            with chart_tab:
                chart = sequential_chart(result)
                st.plotly_chart(chart, width="stretch", config={"displaylogo": False})
            with table_tab:
                st.dataframe(result.boundaries, hide_index=True, width="stretch")
                if not result.history.empty:
                    st.dataframe(result.history, hide_index=True, width="stretch")
            with st.expander("Assumptions"):
                for note in ASSUMPTIONS:
                    st.write(note)
                st.caption(
                    "Plan settings lock when outcomes are entered. To use a different plan, create another analysis or clear the outcomes first. Prior saved versions remain available."
                )
            last = (
                projects.store().get_run(current["last_run_id"]) if current["last_run_id"] else None
            )
            if (
                last is None
                or last["fingerprint"] != key
                or last["notes"] != current["notes"]
                or last["analysis_name"] != current["name"]
                or last["dataset_name"] != projects.dataset()["name"]
            ):
                snapshot = projects.capture_run(result, pd.DataFrame(), settings, current["view"])
                previous = current["last_run_id"]
                current["last_run_id"] = snapshot["id"]
                if not projects.persist(run=snapshot):
                    current["last_run_id"] = previous
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr(
                    "sequential-plan.json",
                    json.dumps(
                        {"settings": settings, "result": pack(result), "notes": current["notes"]},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("summary.csv", result.comparison.to_csv(index=False))
                bundle.writestr("thresholds.csv", result.boundaries.to_csv(index=False))
                bundle.writestr("ordered-outcomes.csv", result.history.to_csv(index=False))
                bundle.writestr("sequential-chart.html", chart.to_html(include_plotlyjs=True))
                bundle.writestr("README.txt", "\n".join(ASSUMPTIONS))
            st.download_button(
                "Download test plan ↓", archive.getvalue(), "sequential-plan.zip", "application/zip"
            )
        except ValueError as exc:
            st.error(str(exc))
    projects.report_shortcut()
    if state.get("save_error"):
        saved.error("Not saved")
        st.error(state.save_error)
        st.download_button(
            "Download unsaved draft",
            json.dumps(state.project_doc, indent=2),
            "unsaved-project.json",
            "application/json",
        )
        if st.button("Reload saved project"):
            projects.activate(state.project_path)
            st.rerun()
    else:
        saved.caption("✓ Saved · " + state.saved_at[11:19] + " UTC")
