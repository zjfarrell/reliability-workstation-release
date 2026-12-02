"""Eyring controls in the shared Mechanism models workspace."""

import streamlit as st

from eyring_models import FORMS, STRESSES, VIEWS, stress_info
from stress_units import STRESS_TYPES, convert_stress


def setup(old):
    state = st.session_state
    st.selectbox("Eyring form", FORMS, key="p_eyring_form")
    if state.p_eyring_form == FORMS[0]:
        return
    st.selectbox("Secondary stress", list(STRESSES), key="p_eyring_stress_type")
    kind = state.p_eyring_stress_type
    code = STRESSES[kind][0]
    key = "eyring_" + code + "_unit"
    st.selectbox("Secondary stress unit", STRESS_TYPES[kind], key="p_" + key)
    if old[key] != state["p_" + key]:
        for prefix in ["a", "b"]:
            for field in ["use", "test", "basis"]:
                k = "p_" + prefix + "_eyring_" + code + "_" + field
                state[k] = float(convert_stress(state[k], old[key], state["p_" + key]))
    if kind == "Custom":
        st.text_input("Stress name", key="p_eyring_custom_name", max_chars=60)
        st.text_input("Stress unit label", key="p_eyring_custom_unit", max_chars=30)


def controls(prefix):
    state = st.session_state
    secondary = state.p_eyring_form != FORMS[0]
    from mechanism_fitting_ui import controls as fitting_controls

    fitted_mode = fitting_controls(prefix)
    a, b = st.columns(2)
    if not fitted_mode:
        a.number_input(
            "Activation energy Ea (eV)",
            min_value=0.0,
            max_value=10.0,
            step=0.01,
            format="%.6g",
            key="p_" + prefix + "_eyring_ea",
        )
        b.number_input(
            "Temperature exponent α",
            min_value=-20.0,
            max_value=20.0,
            step=0.1,
            format="%.6g",
            key="p_" + prefix + "_eyring_alpha",
            help="Life is proportional to T^α. Classical Eyring uses −1; 0 removes this prefactor.",
        )
    if secondary:
        s = {k[2:]: v for k, v in state.items() if k.startswith("p_")}
        _kind, code, unit, name, label = stress_info(s)
        key = "p_" + prefix + "_eyring_" + code + "_"
        form = "power" if state.p_eyring_form == FORMS[1] else "exponential"
        a, b = st.columns(2)
        if not fitted_mode:
            a.number_input(
                "Stress coefficient B",
                min_value=-1e6,
                max_value=1e6,
                format="%.6g",
                key=key + "b_" + form,
                help="Signed coefficient in log life. A negative value usually shortens life as stress rises.",
            )
        b.number_input(
            "Stress normalization S₀ (" + label + ")",
            min_value=1e-12,
            max_value=1e15,
            format="%.7g",
            key=key + "basis",
            help="Fixed scale used by your coefficients: ln(S/S₀) for power stress or S/S₀ for exponential stress. Unit conversion preserves it. Changing this scale alone can change predictions.",
        )
        st.checkbox("Temperature–stress interaction", key="p_eyring_interaction")
        if state.p_eyring_interaction and not fitted_mode:
            st.number_input(
                "Interaction coefficient C (K)",
                min_value=-1e6,
                max_value=1e6,
                format="%.6g",
                key=key + "c_" + form,
                help="Adds C/T to B, so the stress effect depends on absolute temperature.",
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
        if secondary:
            maximum = 100.0 if unit == "%RH" else 1.0 if unit == "RH fraction" else 1e15
            col.number_input(
                side.title() + " " + name.lower() + " (" + label + ")",
                min_value=1e-12,
                max_value=maximum,
                format="%.7g",
                key=key + side,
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
            )
    views = VIEWS if secondary else [VIEWS[0], VIEWS[2]]
    if state.p_eyring_plot_view not in views:
        state.p_eyring_plot_view = views[0]
    a, b = st.columns(2)
    if not state.get("p_mission_enabled", False):
        a.selectbox("Chart", views, key="p_eyring_plot_view")
    b.checkbox("Show both designs", key="p_show_comparison", disabled=not state.p_compare_enabled)
