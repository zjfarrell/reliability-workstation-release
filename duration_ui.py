"""Duration planning within the shared Test Planning workspace."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from duration_planning import (
    DURATION_ASSUMPTIONS,
    calculate_duration,
    duration_chart,
    saved_sources,
    source_key,
)
from planning import MAX_UNITS
from projects import fingerprint
from snapshots import pack
from stress_units import stress_label
from workflow_ui import section

EMPTY = "Choose a saved fit"
MANUAL = "Assumed shape"
TIME_UNITS = ["hours", "cycles", "days", "months", "years", "missions"]


def render_source():
    state = st.session_state
    sources = saved_sources(projects.store().runs())
    pinned = state.p_duration_source
    if pinned:
        sources[source_key(pinned)] = pinned
    selected = (
        source_key(pinned)
        if pinned
        else MANUAL
        if state.p_duration_source_mode == MANUAL
        else EMPTY
    )
    from model_library import duration_source_changes
    from model_library_ui import model_picker, source_actions

    choice = model_picker(
        "Model source", sources, selected, "choose_duration_source", MANUAL, EMPTY
    )
    if choice != selected:
        source = deepcopy(sources.get(choice))
        state.p_duration_source = source
        state.p_duration_source_mode = MANUAL if choice == MANUAL else "Saved analysis"
        if source:
            settings = {k: state.get("p_" + k, v) for k, v in projects.active()["settings"].items()}
            updated, _ = duration_source_changes(settings, source, reset_conditions=True)
            for k in (
                "unit",
                "mission",
                "duration_time",
                "conditions",
                "duration_use_stress",
                "duration_use_stress2",
                "duration_test_stress",
                "duration_test_stress2",
            ):
                state["p_" + k] = updated[k]
    source = state.p_duration_source
    if source:
        st.caption(f"Shape from saved fit: β = {source['parameters']['beta']:.5g}")
        source_actions(source, destination="duration")


def setup():
    state = st.session_state
    source = state.p_duration_source
    if source is None and state.p_duration_source_mode == MANUAL:
        st.number_input(
            "Weibull shape (β)",
            min_value=0.01,
            max_value=1000.0,
            format="%.6g",
            key="p_duration_beta",
        )
    solve_col, exposure_col = st.columns(2)
    solve_col.selectbox("Solve for", ["Test duration", "Sample size"], key="p_duration_solve")
    if state.p_duration_solve == "Test duration":
        exposure_col.number_input(
            "Test units", min_value=1, max_value=MAX_UNITS, step=1, key="p_duration_units"
        )
    else:
        exposure_col.number_input(
            f"Test duration per unit ({state.p_unit})",
            min_value=0.000001,
            max_value=1e12,
            format="%.8g",
            key="p_duration_time",
        )
    if source and source["kind"] == "alt":
        st.markdown("**Use & test conditions**")
        for suffix in ("", "2") if source["settings"].get("stress_unit2") else ("",):
            name = stress_label(source["settings"], bool(suffix))
            a, b = st.columns(2)
            a.number_input("Use " + name, format="%.8g", key="p_duration_use_stress" + suffix)
            b.number_input("Test " + name, format="%.8g", key="p_duration_test_stress" + suffix)
    st.caption("Zero failures · fixed Weibull shape")


def render_duration(saved, tabs):
    state = st.session_state
    state.p_selected = "Weibull zero-failure"
    state.p_plot_view = "Units vs duration"
    plan_tab = tabs
    with plan_tab:
        render_source()
        # Source changes must update units/stresses before their widgets render.
        with section("Test exposure"):
            setup()
        with section("Operating life & acceptance criteria"):
            a, b = st.columns([2, 1])
            a.number_input(
                "Operating life", min_value=0.000001, max_value=1e12, format="%.8g", key="p_mission"
            )
            units = list(dict.fromkeys([*TIME_UNITS, state.p_unit]))
            b.selectbox(
                "Time unit",
                units,
                key="p_unit",
                disabled=state.p_duration_source is not None,
                help="Saved fits retain their original time unit.",
            )
            st.text_input("Test conditions", key="p_conditions", max_chars=200)
            st.text_area("Pass criterion", key="p_criterion", max_chars=1000)
        if state.p_mission is not None:
            st.caption(
                f"Operating life: {state.p_mission:,.6g} {state.p_unit} · Target: {state.p_reliability:g}% reliability"
            )
    projects.sync_controls()
    projects.persist()
    current = projects.active()
    settings = deepcopy(current["settings"])
    key = fingerprint([], settings)
    with plan_tab:
        try:
            if state.get("analysis_key") != key:
                state.result = calculate_duration(settings)
                state.analysis_key = key
            result = state.result
            a, b, c = st.columns(3)
            a.metric("Test units", f"{result.units:,}")
            b.metric(f"Duration per unit ({result.unit})", f"{result.duration:,.6g}")
            c.metric("Acceleration factor", f"{result.acceleration:,.5g}×")
            st.success(
                f"Test all {result.units:,} units for at least {result.duration:,.8g} {result.unit} each. Accept with zero failures."
            )
            st.caption(
                f"{settings['confidence']:g}% confidence, conditional on fixed shape and acceleration; fitted parameter uncertainty is excluded."
            )
            for notice in result.notices:
                st.warning(notice)
            chart_tab, table_tab = st.tabs(["Chart", "Units versus duration"])
            with chart_tab:
                chart = duration_chart(result)
                st.plotly_chart(chart, width="stretch", config={"displaylogo": False})
            with table_tab:
                st.dataframe(
                    result.alternatives.rename(
                        columns={"Duration per unit": f"Duration per unit ({result.unit})"}
                    ),
                    hide_index=True,
                    width="stretch",
                )
            with st.expander("Source & assumptions"):
                if result.source:
                    source = result.source
                    st.write(f"{source['analysis_name']} · {source['model']}")
                    st.caption(f"Saved {source['saved_at']} · Run {source['run_id']}")
                st.caption(
                    f"Fixed shape β = {result.shape:.8g} · Fixed acceleration = {result.acceleration:.8g}"
                )
                for note in DURATION_ASSUMPTIONS:
                    st.write(note)
                st.code(
                    "n × (acceleration × test duration / use mission)^β ≥ ln(1 − confidence) / ln(target reliability)",
                    language=None,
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
                    "duration-plan.json",
                    json.dumps(
                        {"settings": settings, "result": pack(result), "notes": current["notes"]},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("summary.csv", result.comparison.to_csv(index=False))
                bundle.writestr(
                    "alternatives.csv",
                    result.alternatives.rename(
                        columns={"Duration per unit": f"Duration per unit ({result.unit})"}
                    ).to_csv(index=False),
                )
                bundle.writestr("units-versus-duration.html", chart.to_html(include_plotlyjs=True))
                bundle.writestr("README.txt", "\n".join(DURATION_ASSUMPTIONS))
            st.download_button(
                "Download test plan ↓", archive.getvalue(), "duration-plan.zip", "application/zip"
            )
        except ValueError as exc:
            if settings["mission"] is None:
                st.info("Enter the required operating life to calculate your test plan.")
            elif settings["duration_source"] is None and settings["duration_source_mode"] != MANUAL:
                st.info(str(exc))
            else:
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
