"""Optional explanations of fit metrics, kept out of the main results flow."""

import streamlit as st

from fit_quality import METRIC_GUIDE, METRIC_SOURCES


def render_metric_guide() -> None:
    with st.expander("What do these fit metrics mean?", expanded=False):
        for label, explanation in METRIC_GUIDE:
            st.markdown(f"**{label}.** {explanation}")
        st.write(
            "There is no universally best metric. Use relative ranking, calibrated checks, "
            "diagnostic plots and engineering knowledge together. Checks across candidate "
            "families are exploratory and are not adjusted for model selection."
        )
        st.caption(
            "This app calibrates standard-family KS and Pearson tests for uncensored data "
            "or a confirmed common fixed stopping time. Other censoring designs and mixture "
            "families currently require visual assessment. The comparison-table "
            "Anderson–Darling score has no universal pass threshold."
        )
        st.markdown(" · ".join(f"[{label}]({url})" for label, url in METRIC_SOURCES))
