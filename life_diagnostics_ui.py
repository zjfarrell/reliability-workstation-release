"""Compact controls and explicitly requested, persisted bootstrap testing."""

import pandas as pd
import streamlit as st

from life_gof import current_test as current_test
from life_gof import eligibility, run_tests
from workflow_ui import section


def render_tests(name, data, settings, key):
    state = st.session_state
    with section("Goodness-of-fit tests"):
        if (data.Status == "Censored").any():
            st.selectbox(
                "Censoring design",
                ["Not specified", "Common fixed end"],
                key="p_gof_design",
                help="Select Common fixed end only when every unit shared an independently fixed stopping time. Matching recorded censor times alone does not establish the design.",
            )
        a, b = st.columns(2)
        a.selectbox("Bootstrap replicates", [199, 499, 999, 1999], key="p_gof_replicates")
        b.number_input(
            "Simulation seed", min_value=0, max_value=2**32 - 1, step=1, key="p_gof_seed"
        )
        reason = eligibility(name, data, settings, state.p_gof_design)
        if reason:
            st.caption(reason)
        if st.button("Run goodness-of-fit tests", disabled=reason is not None):
            try:
                with st.spinner("Simulating and refitting the selected family…"):
                    payload = run_tests(
                        name,
                        data,
                        settings,
                        state.p_gof_design,
                        state.p_gof_replicates,
                        state.p_gof_seed,
                    )
                state.p_gof_result = {
                    "input_key": key,
                    "model": name,
                    "payload": payload,
                    **{k: state["p_" + k] for k in ["gof_design", "gof_replicates", "gof_seed"]},
                }
            except (ValueError, RuntimeError, FloatingPointError) as exc:
                state.p_gof_result = None
                st.error(str(exc))
        view = {
            k: state["p_" + k] for k in ["gof_result", "gof_design", "gof_replicates", "gof_seed"]
        }
        payload = current_test(view, name, key)
        if payload:
            st.dataframe(pd.DataFrame(payload["tests"]), hide_index=True, width="stretch")
            st.caption(
                f"{payload['replicates']} refitted simulations · p-value resolution {1 / (payload['replicates'] + 1):.4g} · large p-values do not prove fit"
            )
            with st.expander("Test details"):
                st.dataframe(pd.DataFrame(payload["bins"]), hide_index=True, width="stretch")
                st.write(
                    {
                        "Diagnostic MLE parameters": payload["parameters"],
                        "Order": payload["parameter_order"],
                    }
                )
                for note in payload["notes"]:
                    st.write(note)
        elif state.p_gof_result:
            st.caption(
                "Saved test belongs to different inputs or test settings. Run tests to update."
            )
    return payload
