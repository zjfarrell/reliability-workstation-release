"""Concise test planning controls with shared local projects and reports."""

import io
import json
import zipfile

import pandas as pd
import streamlit as st

import project_ui as projects
from planning import (
    ASSUMPTIONS,
    MAX_UNITS,
    calculate_plan,
    failure_count,
    percent_value,
    plan_chart,
)
from projects import fingerprint
from snapshots import pack
from workflow_ui import section


def render():
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Test Planning")
    projects.analysis_details()
    tabs = st.container()
    plan_tab = tabs
    with plan_tab, section("Test setup"):
        st.selectbox(
            "Task",
            [
                "Plan a test",
                "Plan test duration",
                "MTBF / MTTF",
                "Sequential testing",
                "Evaluate a test",
            ],
            key="p_mode",
        )
        target_col, confidence_col, count_col = st.columns(3)
        if st.session_state.p_mode not in {"MTBF / MTTF", "Sequential testing"}:
            target_col.number_input(
                "Target reliability (%)",
                min_value=0.01,
                max_value=99.9999999999,
                step=0.5,
                format="%.8g",
                key="p_reliability",
            )
            confidence_col.number_input(
                "Confidence level (%)",
                min_value=50.0,
                max_value=99.9999999999,
                step=0.5,
                format="%.8g",
                key="p_confidence",
                help="One-sided lower confidence bound on mission reliability.",
            )
        if st.session_state.p_mode == "Plan a test":
            count_col.number_input(
                "Allowed failures", min_value=0, max_value=1000, step=1, key="p_allowed_failures"
            )
        elif st.session_state.p_mode == "Evaluate a test":
            count_col.number_input(
                "Units tested",
                min_value=1,
                max_value=MAX_UNITS,
                step=1,
                key="p_sample_size",
                help="All units in the completed fixed sample; include failures. Do not count incomplete units as passes.",
            )
            count_col.number_input(
                "Observed failures",
                min_value=0,
                max_value=MAX_UNITS,
                step=1,
                key="p_observed_failures",
            )
        if st.session_state.p_mode not in {
            "Plan test duration",
            "MTBF / MTTF",
            "Sequential testing",
        }:
            st.caption("Exact binomial · one-sided bound")
    if st.session_state.p_mode == "Sequential testing":
        from sequential_ui import render_sequential

        render_sequential(saved, tabs)
        return
    if st.session_state.p_mode == "MTBF / MTTF":
        from mean_ui import render_mean

        render_mean(saved, tabs)
        return
    if st.session_state.p_mode == "Plan test duration":
        from duration_ui import render_duration

        render_duration(saved, tabs)
        return
    st.session_state.p_selected = "Exact binomial"
    st.session_state.p_plot_view = "Chance of passing"
    with plan_tab:
        protocol = st.session_state.p_mission_profile_source
        if protocol:
            profile = protocol["profile"]
            st.caption(
                f"Pinned mission: {profile['name']} · version {profile['revision']} · {protocol['repetitions']:g} repetitions"
            )
            from mission_workspace import profile_frame

            st.dataframe(profile_frame(profile), hide_index=True, width="stretch")
            a, b = st.columns(2)
            if a.button("Open mission analysis"):
                from model_library_ui import open_analysis

                open_analysis(protocol["analysis_id"], remember=True, workspace="mission")
            if b.button(
                "Detach mission profile", help="Keep the duration and criteria as editable inputs."
            ):
                st.session_state.p_mission_profile_source = None
                projects.sync_controls()
                projects.persist()
                st.rerun()
        with section("Operating life & acceptance criteria"):
            left, right = st.columns([2, 1])
            left.number_input(
                "Mission elapsed time" if protocol else "Operating life",
                min_value=0.000001,
                max_value=1e15,
                format="%.6g",
                key="p_mission",
                disabled=bool(protocol),
            )
            right.selectbox(
                "Time unit",
                list(
                    dict.fromkeys(
                        [
                            "hours",
                            "cycles",
                            "days",
                            "months",
                            "years",
                            "missions",
                            st.session_state.p_unit,
                        ]
                    )
                ),
                key="p_unit",
                disabled=bool(protocol),
            )
            st.text_input("Test conditions", key="p_conditions", max_chars=200)
            st.text_area("Pass criterion", key="p_criterion", max_chars=1000)
        if st.session_state.p_mission is not None:
            st.caption(
                f"{st.session_state.p_mission:,.6g} {st.session_state.p_unit} per unit · {st.session_state.p_conditions}"
            )
    projects.sync_controls()
    projects.persist()
    current = projects.active()
    settings = dict(current["settings"])
    key = fingerprint([], settings)
    with plan_tab:
        try:
            if st.session_state.get("analysis_key") != key:
                st.session_state.result = calculate_plan(settings)
                st.session_state.analysis_key = key
            result = st.session_state.result
            from allocation_requirement_ui import show_assessment

            show_assessment(result, settings, (current or {}).get("view", {}))
            planning = result.mode == "Plan a test"
            a, b, c = st.columns(3)
            a.metric("Required units" if planning else "Units tested", f"{result.units:,}")
            b.metric(
                "Allowed failures" if planning else "Observed failures", f"{result.failures:,}"
            )
            bound_label = (
                f"{result.lower_bound:.3%}"
                if result.lower_bound < 0.9999
                else percent_value(result.lower_bound) + "%"
            )
            c.metric(
                "Reliability lower bound",
                bound_label,
                help=f"{settings['confidence']:g}% one-sided bound at the displayed failure count.",
            )
            if planning:
                st.success(
                    f"Test {result.units:,} units for the specified mission. Accept with at most {failure_count(result.failures)}."
                )
            elif result.demonstrated:
                st.success(
                    f"Target demonstrated: at least {settings['reliability']:g}% reliability at {settings['confidence']:g}% confidence."
                )
            else:
                st.warning(f"Target not demonstrated at {settings['confidence']:g}% confidence.")
            st.caption(
                "Fix the sample and acceptance rule before testing; assess after every unit has a pass/fail outcome."
            )
            chart_tab, table_tab = st.tabs(["Chart", "Alternatives"])
            with chart_tab:
                chart = plan_chart(result)
                st.plotly_chart(chart, width="stretch", config={"displaylogo": False})
            st.caption(
                "Chance of passing at each actual reliability; this is different from the confidence level."
                if planning
                else "Curve uses the observed failure count as its threshold. It does not reconstruct a predeclared test plan."
            )
            with table_tab:
                st.dataframe(
                    result.alternatives,
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Required units": st.column_config.NumberColumn(format="%d"),
                        "Reliability lower bound (%)": st.column_config.NumberColumn(format="%.6f"),
                    },
                )
                if planning and result.alternatives["Required units"].isna().any():
                    st.caption(f"Blank sample sizes exceed the {MAX_UNITS:,}-unit planning limit.")
            with st.expander("Assumptions & calculation"):
                for note in ASSUMPTIONS:
                    st.write(note)
                st.caption(
                    "Sample size solves P(failures ≤ allowed | target reliability) ≤ 1 − confidence. Bounds use the exact binomial tail."
                )
            last = (
                projects.store().get_run(current["last_run_id"]) if current["last_run_id"] else None
            )
            from allocation_workflow import requirement_changed

            if (
                last is None
                or requirement_changed(last, current)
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
                    "test-plan.json",
                    json.dumps(
                        {
                            "settings": settings,
                            "result": pack(result),
                            "notes": current["notes"],
                            "allocation_requirement": (current or {}).get("allocation_requirement"),
                        },
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("summary.csv", result.comparison.to_csv(index=False))
                bundle.writestr("alternatives.csv", result.alternatives.to_csv(index=False))
                bundle.writestr("chance-of-passing.html", chart.to_html(include_plotlyjs=True))
                bundle.writestr("README.txt", "\n".join(ASSUMPTIONS))
            st.download_button(
                "Download test plan ↓", archive.getvalue(), "test-plan.zip", "application/zip"
            )
        except ValueError as exc:
            st.error(str(exc))
    projects.report_shortcut()
    if st.session_state.get("save_error"):
        saved.error("Not saved")
        st.error(st.session_state.save_error)
        st.download_button(
            "Download unsaved draft",
            json.dumps(st.session_state.project_doc, indent=2),
            "unsaved-project.json",
            "application/json",
        )
        if st.button("Reload saved project"):
            projects.activate(st.session_state.project_path)
            st.rerun()
    else:
        saved.caption("✓ Saved · " + st.session_state.saved_at[11:19] + " UTC")
