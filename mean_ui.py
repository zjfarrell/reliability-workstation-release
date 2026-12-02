"""MTBF/MTTF controls, saved calculations, and reports."""

import io
import json
import zipfile

import pandas as pd
import streamlit as st

import project_ui as projects
from mean_planning import (
    ASSUMPTIONS,
    ENDINGS,
    INTERVALS,
    MAX_FAILURES,
    SOLVES,
    calculate_mean,
    mean_chart,
)
from planning import failure_count, percent_value
from projects import fingerprint
from snapshots import pack
from workflow_ui import section


def render_mean(saved, tabs):
    state = st.session_state
    plan_tab = tabs
    with plan_tab:
        st.radio(
            "Measure",
            ["MTTF", "MTBF"],
            horizontal=True,
            key="p_mean_measure",
            format_func=lambda v: (
                "MTTF · Time to first failure" if v == "MTTF" else "MTBF · Time between failures"
            ),
        )
        st.caption(
            "Exponential lifetimes · constant failure rate"
            if state.p_mean_measure == "MTTF"
            else "Repairable systems · constant failure-event rate"
        )
    with plan_tab, section("Test setup"):
        left, right = st.columns(2)
        left.selectbox("Solve for", SOLVES, key="p_mean_solve")
        right.selectbox(
            "Test ends at",
            ENDINGS,
            key="p_mean_ending",
            help="Declare the stopping rule before testing. Fixed exposure means total operating time; fixed failure count requires at least one failure.",
        )
        left.selectbox("Confidence interval", INTERVALS, key="p_mean_interval")
        right.selectbox(
            "Exposure unit", ["hours", "cycles", "days", "months", "years"], key="p_mean_unit"
        )
        measure, unit, solve = state.p_mean_measure, state.p_mean_unit, state.p_mean_solve
        if solve != "Mean-life lower bound":
            left.number_input(
                f"Target {measure} lower bound ({unit})",
                min_value=0.000001,
                max_value=1e12,
                format="%.8g",
                key="p_mean_target",
            )
        if solve != "Total exposure":
            right.number_input(
                f"Total operating exposure ({unit})",
                min_value=0.000001,
                max_value=1e12,
                format="%.8g",
                key="p_mean_exposure",
                help="Sum operating time across all units, including failure-free observations. Exclude repair downtime and time after a nonrepairable unit fails.",
            )
        if solve != "Failures":
            left.number_input(
                "Failures",
                min_value=0,
                max_value=MAX_FAILURES,
                step=1,
                key="p_mean_failures",
                help="Use a positive count for a failure-terminated test.",
            )
        if solve != "Confidence":
            right.number_input(
                "Mean-life confidence (%)",
                min_value=50.0,
                max_value=99.9999,
                format="%.8g",
                key="p_mean_confidence",
            )
    state.p_selected = measure
    state.p_plot_view = "Mean-life bound vs exposure"
    projects.sync_controls()
    projects.persist()
    current = projects.active()
    settings = dict(current["settings"])
    key = fingerprint([], settings)
    with plan_tab:
        try:
            if state.get("analysis_key") != key:
                state.result = calculate_mean(settings)
                state.analysis_key = key
            result = state.result
            a, b, c, d = st.columns(4)
            a.metric(f"{measure} lower bound ({unit})", f"{result.lower:,.6g}")
            b.metric(f"Total exposure ({unit})", f"{result.exposure:,.6g}")
            c.metric(
                "Maximum failures"
                if solve == "Failures" and result.ending == "Fixed exposure"
                else "Stopping count"
                if result.ending == "Fixed failure count"
                else "Failures",
                f"{result.failures:,}",
            )
            d.metric("Confidence", percent_value(result.confidence) + "%")
            if solve in {"Total exposure", "Failures"}:
                if result.ending == "Fixed exposure":
                    st.success(
                        f"Accumulate {result.exposure:,.8g} {unit} of total operating exposure. Accept with at most {failure_count(result.failures)}."
                    )
                else:
                    st.info(
                        f"Stop at failure {result.failures:,}. To meet the target, total operating exposure at that failure must be at least {result.exposure:,.8g} {unit}."
                    )
            if result.interval == "Two-sided interval":
                high = f"{result.upper:,.8g}" if result.upper is not None else "unbounded"
                st.caption(f"{measure} interval: {result.lower:,.8g} to {high} {unit}.")
            st.caption("Exposure is summed across all units; it is not calendar duration.")
            for notice in result.notices:
                st.warning(notice)
            chart_tab, table_tab = st.tabs(["Chart", "Calculation tables"])
            with chart_tab:
                chart = mean_chart(result)
                st.plotly_chart(chart, width="stretch", config={"displaylogo": False})
            st.caption("Failure count, confidence, and stopping rule held fixed.")
            with table_tab:
                st.dataframe(result.comparison, hide_index=True, width="stretch")
                st.dataframe(result.alternatives, hide_index=True, width="stretch")
            with st.expander("Assumptions"):
                for note in ASSUMPTIONS:
                    st.write(note)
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
                    "mean-life-plan.json",
                    json.dumps(
                        {"settings": settings, "result": pack(result), "notes": current["notes"]},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("summary.csv", result.comparison.to_csv(index=False))
                bundle.writestr("sensitivity.csv", result.alternatives.to_csv(index=False))
                bundle.writestr("mean-life-vs-exposure.html", chart.to_html(include_plotlyjs=True))
                bundle.writestr("README.txt", "\n".join(ASSUMPTIONS))
            st.download_button(
                "Download test plan ↓", archive.getvalue(), "mean-life-plan.zip", "application/zip"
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
