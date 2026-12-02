"""Compact thermal-cycle inputs within the shared mechanism workspace."""

import streamlit as st

from stress_units import convert_stress
from thermal_cycling import MODELS, VIEWS


def setup(old):
    state = st.session_state
    st.selectbox("Thermal temperature unit", ["°C", "K", "°F"], key="p_thermal_temp_unit")
    if old["thermal_temp_unit"] != state.p_thermal_temp_unit:
        for prefix in ["a", "b"]:
            for side in ["use", "test"]:
                for end in ["min", "max"]:
                    key = "p_" + prefix + "_thermal_" + side + "_" + end
                    state[key] = float(
                        convert_stress(
                            state[key], old["thermal_temp_unit"], state.p_thermal_temp_unit
                        )
                    )
    if not state.get("p_mission_enabled", False):
        st.number_input(
            "Test cycles", min_value=0.0, max_value=1e15, format="%.7g", key="p_thermal_test_cycles"
        )
    if not state.get("p_mission_enabled", False):
        st.number_input(
            "Target use cycles",
            min_value=0.0,
            max_value=1e15,
            format="%.7g",
            key="p_thermal_target_cycles",
        )


def controls(prefix):
    state = st.session_state
    nl = state.p_mechanism == MODELS[1]
    code = "nl" if nl else "cm"
    from thermal_fitting_ui import controls as fit_controls

    fitted = fit_controls(prefix)
    cols = st.columns(3 if nl else 1)
    if not fitted:
        cols[0].number_input(
            "Temperature-range exponent n",
            min_value=0.0,
            max_value=20.0,
            step=0.1,
            format="%.6g",
            key="p_" + prefix + "_thermal_n_" + code,
        )
    if nl and not fitted:
        cols[1].number_input(
            "Frequency exponent m",
            min_value=0.0,
            max_value=5.0,
            step=0.01,
            format="%.6g",
            key="p_" + prefix + "_thermal_m",
            help="Positive m convention: cycle life is proportional to frequency raised to m.",
        )
        cols[2].number_input(
            "Activation energy Ea (eV)",
            min_value=0.0,
            max_value=10.0,
            step=0.01,
            format="%.6g",
            key="p_" + prefix + "_thermal_ea",
        )
    for col, side in zip(st.columns(2), ["use", "test"], strict=False):
        col.markdown("**" + side.title() + " cycle**")
        for end in ["min", "max"]:
            col.number_input(
                side.title()
                + " "
                + ("minimum" if end == "min" else "maximum")
                + " ("
                + state.p_thermal_temp_unit
                + ")",
                min_value=-1e6,
                max_value=1e6,
                format="%.7g",
                key="p_" + prefix + "_thermal_" + side + "_" + end,
            )
        col.number_input(
            side.title() + " frequency (cycles/hour)",
            min_value=1e-9,
            max_value=1e9,
            format="%.7g",
            key="p_" + prefix + "_thermal_" + side + "_frequency",
            help="Full repeating cycles per hour. 1/24 = one cycle/day. Includes dwell and ramp time in the full cycle period.",
        )
    if not fitted:
        st.checkbox("Project cycle life from a reference", key="p_thermal_reference_enabled")
    if state.p_thermal_reference_enabled and not fitted:
        st.number_input(
            "Reference life at test conditions (cycles)",
            min_value=1e-12,
            max_value=1e15,
            format="%.7g",
            key="p_" + prefix + "_thermal_reference_cycles",
        )
    a, b = st.columns(2)
    if not state.get("p_mission_enabled", False):
        a.selectbox("Chart", VIEWS, key="p_thermal_plot_view")
    b.checkbox("Show both designs", key="p_show_comparison", disabled=not state.p_compare_enabled)


def elapsed(design):
    with st.expander("Elapsed time"):
        a, b, c = st.columns(3)
        a.metric(
            "Elapsed-time acceleration factor",
            f"{design['time_af']:,.6g}",
            help="Cycle AF × test frequency / use frequency; assumes continuously repeating cycles.",
        )
        b.metric("Equivalent use hours", f"{design['use_hours']:,.6g}")
        c.metric("Required test hours", f"{design['test_hours']:,.6g}")
        if design["projected_hours"] is not None:
            st.metric("Projected use life (hours)", f"{design['projected_hours']:,.6g}")
