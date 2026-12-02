"""Crack-growth mode within Physics of Failure."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from crack_growth import NOTES, PARAMETERS, calculate, chart, history_frame
from projects import fingerprint
from snapshots import pack
from workflow_ui import section


def render():
    state = st.session_state
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Physics of Failure")
    st.caption("Crack growth · unnotched thin plates")
    projects.analysis_details()
    analysis_tab = st.container()
    with analysis_tab, section("Analysis setup"):
        st.selectbox("Predict to", ["Fracture", "Target crack size"], key="p_endpoint")
        st.caption("Loading: zero to maximum force · R = 0")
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
        st.selectbox(
            "Crack geometry",
            ["Edge", "Centre"],
            key="p_" + prefix + "_geometry",
            help="Through-thickness crack. For centre cracks, a is half the total crack length (2a).",
        )
        a, b, c = st.columns(3)
        for i, key in enumerate(PARAMETERS):
            if key == "target" and state.p_endpoint != "Target crack size":
                continue
            lo, hi = (1e-30, 1.0) if key == "C" else (0.1, 10.0) if key == "m" else (1e-6, 1e6)
            hints = {
                "C": "da/dN in metres/cycle, delta K in MPa sqrt(m). C must match these units and the exponent m.",
                "initial": "Edge crack length or centre crack half-length. Must be below W/2.",
                "target": "Edge crack length or centre crack half-length. Must exceed initial a and be at most W/2.",
                "load": "Maximum tensile force in kN, not stress. Constant cycles from zero to this force.",
            }
            [a, b, c][i % 3].number_input(
                PARAMETERS[key],
                min_value=lo,
                max_value=hi,
                format="%.6e" if key == "C" else "%.7g",
                step=1e-12 if key == "C" else 0.1,
                key="p_" + prefix + "_" + key,
                help=hints.get(key),
            )
        a, b = st.columns(2)
        a.selectbox(
            "Chart",
            ["Crack size vs cycles", "Stress intensity vs crack size", "Growth rate vs crack size"],
            key="p_plot_view",
        )
        b.checkbox(
            "Show both designs", key="p_show_comparison", disabled=not state.p_compare_enabled
        )
        st.checkbox(
            "Show simplified model",
            key="p_show_simplified",
            help="Constant stress and geometry factor; dashed lines. Each model has its own fracture endpoint.",
        )
    projects.sync_controls()
    current = projects.active()
    settings = deepcopy(current["settings"])
    key = fingerprint([], settings)
    result = None
    with analysis_tab:
        try:
            if (
                state.get("analysis_key") != key
                or getattr(state.get("result"), "workspace", None) != "physics_crack"
            ):
                state.result = calculate(settings)
                state.analysis_key = key
            result = state.result
        except (ValueError, KeyError, OverflowError) as exc:
            st.error(str(exc))
        if result is not None:
            design = next(d for d in result.designs if d["label"] == state.p_selected)
            a, b, c = st.columns(3)
            prediction = design["updated"]
            a.metric("Cycles to stop", f"{prediction['life']:,.6g}", help=prediction["status"])
            b.metric(
                "Final crack a (mm)",
                f"{prediction['end']:.6g}",
                help="Half-length for a centre crack.",
            )
            c.metric(
                "Cycles to fracture",
                "—"
                if prediction["fracture_life"] is None
                else f"{prediction['fracture_life']:,.6g}",
            )
            st.caption(prediction["status"])
            chart_tab, table_tab = st.tabs(["Chart", "Properties & assumptions"])
            with chart_tab:
                figure = chart(result, **current["view"])
                st.plotly_chart(figure, width="stretch", config={"displaylogo": False})
            for notice in result.notices:
                st.caption(notice)
            st.dataframe(
                result.comparison,
                hide_index=True,
                width="stretch",
                column_config={
                    name: st.column_config.NumberColumn(format="%.6g")
                    for name in result.comparison
                    if name not in {"Design", "Name", "Stop reason", "Simplified stop reason"}
                },
            )
            with table_tab:
                st.dataframe(result.parameters, hide_index=True, width="stretch")
                for note in NOTES:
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
                    "crack-growth.json",
                    json.dumps(
                        {"settings": settings, "view": current["view"], "result": pack(result)},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("design-comparison.csv", result.comparison.to_csv(index=False))
                bundle.writestr("geometry-load-material.csv", result.parameters.to_csv(index=False))
                bundle.writestr(
                    "crack-growth-history.csv", history_frame(result).to_csv(index=False)
                )
                bundle.writestr("chart.html", figure.to_html(include_plotlyjs=True))
                bundle.writestr("assumptions.txt", "\n".join(NOTES))
            st.download_button(
                "Download analysis ↓",
                output.getvalue(),
                "crack-growth-analysis.zip",
                "application/zip",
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
