"""Mechanism models within Physics of Failure."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from mechanism_models import (
    CODES,
    DENSITY_UNITS,
    EYRING_MODEL,
    MODELS,
    THERMAL_MODELS,
    calculate,
    chart,
    prepare_alt,
    result_notes,
)
from projects import fingerprint
from snapshots import pack
from stress_units import convert_stress
from workflow_ui import section


def render():
    state = st.session_state
    # Mission prediction is a downstream workspace. Retain legacy block banks
    # for handoff, but never let them replace this fitted-model view.
    state.p_mission_enabled = False
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Physics of Failure")
    st.caption("Mechanism models")
    projects.analysis_details()
    analysis_tab = st.container()
    with analysis_tab, section("Analysis setup"):
        st.selectbox("Mechanism model", MODELS, key="p_mechanism")
        thermal = state.p_mechanism in THERMAL_MODELS
        old = projects.active()["settings"]
        if thermal:
            from thermal_cycling_ui import setup

            setup(old)
        else:
            time_col, temp_col = st.columns(2)
            time_col.selectbox(
                "Time unit",
                ["hours", "days", "years"],
                key="p_unit",
                help="Labels entered exposure and manual reference life. Fitted observations and predictions convert from stored hours (365.25 days/year).",
            )
            temp_col.selectbox("Temperature unit", ["°C", "K", "°F"], key="p_temp_unit")
            if old["temp_unit"] != state.p_temp_unit:
                for prefix in ["a", "b"]:
                    for side in ["use", "test"]:
                        key = "p_" + prefix + "_" + side + "_temp"
                        state[key] = float(
                            convert_stress(state[key], old["temp_unit"], state.p_temp_unit)
                        )
            if state.p_mechanism == "Black’s equation":
                st.selectbox("Current-density unit", DENSITY_UNITS, key="p_density_unit")
                if old["density_unit"] != state.p_density_unit:
                    for prefix in ["a", "b"]:
                        for side in ["use", "test"]:
                            key = "p_" + prefix + "_" + side + "_j"
                            state[key] = float(
                                convert_stress(
                                    state[key], old["density_unit"], state.p_density_unit
                                )
                            )
            if state.p_mechanism == EYRING_MODEL:
                from eyring_models_ui import setup

                setup(old)
            test_col, use_col = st.columns(2)
            if not state.get("p_mission_enabled", False):
                test_col.number_input(
                    "Test exposure",
                    min_value=0.0,
                    max_value=1e15,
                    format="%.7g",
                    key="p_test_exposure",
                    help="Time at the test conditions, in " + state.p_unit + ".",
                )
            if not state.get("p_mission_enabled", False):
                use_col.number_input(
                    "Target use exposure",
                    min_value=0.0,
                    max_value=1e15,
                    format="%.7g",
                    key="p_target_exposure",
                    help="Time to represent at use conditions, in " + state.p_unit + ".",
                )
    with analysis_tab:
        st.checkbox("Compare another design", key="p_compare_enabled")
        options = ["Design A", "Design B"] if state.p_compare_enabled else ["Design A"]
        if state.p_selected not in options:
            state.p_selected = "Design A"
        st.selectbox(
            "Displayed design", options, key="p_selected", disabled=not state.p_compare_enabled
        )
        prefix = "a" if state.p_selected == "Design A" else "b"
        st.text_input("Design name", key="p_" + prefix + "_name", max_chars=100)
        if thermal:
            from thermal_cycling_ui import controls

            controls(prefix)
        elif state.p_mechanism == EYRING_MODEL:
            from eyring_models_ui import controls

            controls(prefix)
        else:
            from mechanism_fitting_ui import controls as fitting_controls

            fitted_mode = fitting_controls(prefix)
            code = CODES[state.p_mechanism]
            a, b = st.columns(2)
            if not fitted_mode:
                a.number_input(
                    "Activation energy Ea (eV)",
                    min_value=0.0,
                    max_value=10.0,
                    step=0.01,
                    format="%.5g",
                    key="p_" + prefix + "_ea_" + code,
                )
                if code != "arrhenius":
                    b.number_input(
                        "Humidity exponent n" if code == "peck" else "Current-density exponent n",
                        min_value=0.0,
                        max_value=20.0,
                        step=0.1,
                        format="%.5g",
                        key="p_" + prefix + "_n_" + code,
                    )
            for col, side in zip(st.columns(2), ["use", "test"], strict=False):
                col.markdown("**" + side.title() + " conditions**")
                col.number_input(
                    side.title() + " temperature (" + state.p_temp_unit + ")",
                    min_value=-1e6,
                    max_value=1e6,
                    format="%.7g",
                    key="p_" + prefix + "_" + side + "_temp",
                )
                if code == "peck":
                    col.number_input(
                        side.title() + " humidity (%RH)",
                        min_value=1e-9,
                        max_value=100.0,
                        format="%.6g",
                        key="p_" + prefix + "_" + side + "_rh",
                    )
                elif code == "black":
                    col.number_input(
                        side.title() + " current density (" + state.p_density_unit + ")",
                        min_value=1e-12,
                        max_value=1e15,
                        format="%.7g",
                        key="p_" + prefix + "_" + side + "_j",
                        help="Conductor current divided by cross-sectional area; not current alone.",
                    )
            if not fitted_mode:
                st.checkbox("Project life from a reference", key="p_reference_enabled")
                if state.p_reference_enabled:
                    st.number_input(
                        "Reference life at test conditions (" + state.p_unit + ")",
                        min_value=1e-12,
                        max_value=1e15,
                        format="%.7g",
                        key="p_" + prefix + "_reference_life",
                        help="A known life statistic at the entered test conditions. Its projection preserves that statistic; it does not establish survival probability.",
                    )
            a, b = st.columns(2)
            if not state.get("p_mission_enabled", False):
                a.selectbox(
                    "Chart",
                    [
                        "Acceleration factor vs test temperature",
                        "Equivalent exposure vs test temperature",
                    ],
                    key="p_plot_view",
                )
            b.checkbox(
                "Show both designs", key="p_show_comparison", disabled=not state.p_compare_enabled
            )
            if st.button(
                "Fit this model from test data →",
                help="Create or reopen a linked ALT analysis with the physical stress types and model configured. Enter your observations in Your data.",
            ):
                if projects.save_editor():
                    previous = deepcopy(state.project_doc)
                    try:
                        prepare_alt(state.project_doc, projects.active())
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        if projects.persist():
                            projects.activate(state.project_path)
                            st.rerun()
                        state.project_doc = previous
    projects.sync_controls()
    current = projects.active()
    settings = deepcopy(current["settings"])
    key = fingerprint([], settings)
    result = None
    with analysis_tab:
        try:
            if (
                state.get("analysis_key") != key
                or getattr(state.get("result"), "workspace", None) != "physics_mechanism"
            ):
                state.result = calculate(settings)
                state.analysis_key = key
            result = state.result
        except (ValueError, KeyError, OverflowError) as exc:
            st.error(str(exc))
        if result is not None:
            design = next(d for d in result.designs if d["label"] == state.p_selected)
            if result.mission is not None:
                from mission_profiles_ui import results as mission_results

                mission_results(result.mission, state.p_selected)
            else:
                a, b, c = st.columns(3)
                a.metric(
                    "Cycle acceleration factor" if thermal else "Acceleration factor",
                    f"{design['af']:,.6g}",
                    help="Use cycles / test cycles at the same fatigue endpoint."
                    if thermal
                    else "Life at use / life at test. Greater than one means the test accelerates degradation.",
                )
                b.metric(
                    "Equivalent use cycles" if thermal else "Equivalent use exposure",
                    f"{design['equivalent']:,.6g}",
                    help=result.unit,
                )
                c.metric(
                    "Required test cycles" if thermal else "Required test exposure",
                    f"{design['required']:,.6g}",
                    help=result.unit,
                )
                if design["projected"] is not None:
                    st.metric(
                        (
                            "Fitted characteristic life ("
                            if design.get("fit")
                            else "Projected use life ("
                        )
                        + result.unit
                        + ")",
                        f"{design['projected']:,.6g}",
                    )
                if thermal:
                    from thermal_cycling_ui import elapsed

                    elapsed(design)
            from thermal_fitting_ui import results as fitted_results

            fitted_results(result, state.p_selected)
            chart_tab, table_tab = st.tabs(["Chart", "Properties & assumptions"])
            with chart_tab:
                figure = chart(result, **current["view"])
                st.plotly_chart(figure, width="stretch", config={"displaylogo": False})
            for notice in result.notices:
                st.caption(notice)
            from mission_profiles import comparison as mission_comparison

            comparison = (
                mission_comparison(result.mission)
                if result.mission is not None
                else result.comparison
            )
            st.dataframe(
                comparison,
                hide_index=True,
                width="stretch",
                column_config={
                    name: st.column_config.NumberColumn(format="%.6g")
                    for name in comparison
                    if name not in {"Design", "Name"}
                },
            )
            with table_tab:
                st.dataframe(result.parameters, hide_index=True, width="stretch")
                for note in result_notes(result):
                    st.write(note)
            last = (
                projects.store().get_run(current["last_run_id"]) if current["last_run_id"] else None
            )
            if (
                last is None
                or last["fingerprint"] != key
                or last["view"] != current["view"]
                or last["notes"] != current["notes"]
                or last["analysis_name"] != current["name"]
                or last["dataset_name"] != projects.dataset()["name"]
            ):
                snapshot = projects.capture_run(result, pd.DataFrame(), settings, current["view"])
                previous = current["last_run_id"]
                current["last_run_id"] = snapshot["id"]
                if not projects.persist(run=snapshot):
                    current["last_run_id"] = previous
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr(
                    "mechanism-model.json",
                    json.dumps(
                        {"settings": settings, "view": current["view"], "result": pack(result)},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("design-comparison.csv", comparison.to_csv(index=False))
                bundle.writestr(
                    "coefficients-conditions.csv", result.parameters.to_csv(index=False)
                )
                if result.mission is not None:
                    for d in result.mission["designs"]:
                        bundle.writestr(
                            d["label"] + "-profile.csv",
                            pd.DataFrame(d["inputs"]).to_csv(index=False),
                        )
                        bundle.writestr(
                            d["label"] + "-contributions.csv",
                            pd.DataFrame(d["rows"]).to_csv(index=False),
                        )
                for d in result.designs:
                    if d.get("fit"):
                        if thermal:
                            from thermal_fitting import frame

                            bundle.writestr(
                                d["label"] + "-thermal-tests.csv",
                                frame(d["fit"]["rows"], result.temp_unit).to_csv(index=False),
                            )
                        else:
                            from mechanism_fitting import observation_frame

                            bundle.writestr(
                                d["label"] + "-mechanism-tests.csv",
                                observation_frame(result, d).to_csv(index=False),
                            )
                        bundle.writestr(
                            d["label"] + "-fit-parameters.csv",
                            pd.DataFrame(d["fit"]["parameters"]).to_csv(index=False),
                        )
                        bundle.writestr(
                            d["label"] + "-life-predictions.csv",
                            pd.DataFrame(d["predictions"]).to_csv(index=False),
                        )
                bundle.writestr("chart.html", figure.to_html(include_plotlyjs=True))
                bundle.writestr("assumptions.txt", "\n".join(result_notes(result)))
            st.download_button(
                "Download analysis ↓",
                output.getvalue(),
                "mechanism-model-analysis.zip",
                "application/zip",
            )
            if current["last_run_id"] and not state.get("save_error"):
                from mission_workspace_ui import handoff

                handoff(
                    projects.store().get_run(current["last_run_id"]),
                    state.p_selected,
                    "mechanism_mission",
                )
    projects.sync_controls()
    projects.persist()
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
