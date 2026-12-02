"""Visible sections shared by the analysis workspaces."""

from contextlib import contextmanager

import streamlit as st


@contextmanager
def section(title):
    """Keep essential controls visible and separate them from results."""
    with st.container(border=True):
        st.markdown("**" + title + "**")
        yield
