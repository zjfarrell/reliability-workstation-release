"""Strain-life mode within Physics of Failure."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from projects import fingerprint
from snapshots import pack
from strain_life import METHODS, NOTES, PARAMETERS, calculate, chart
from workflow_ui import section


def render():
    state = st.session_state
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Physics of Failure")
    st.caption("Strain–life fatigue · specified material properties")
    projects.analysis_details()
    analysis_tab = st.container()
    with analysis_tab, section("Analysis setup"):
        unit_col, input_col, correction_col = st.columns(3)
        unit_col.selectbox(
            "Stress unit",
            ["MPa", "GPa", "Pa", "psi", "ksi"],
            key="p_unit",
            help="All stress properties and loading use this unit. Changing the label does not convert values.",
        )
        input_col.selectbox(
            "Loading input", ["Strain amplitude", "Stress amplitude"], key="p_input_mode"
        )
        amplitude_col, mean_col = st.columns(2)
        if state.p_input_mode == "Strain amplitude":
            amplitude_col.number_input(
                "Strain amplitude (%)",
                min_value=1e-7,
                max_value=100.0,
                format="%.6g",
                key="p_strain_percent",
                help="Half the strain range: 0.5 means 0.5%, or 0.005 strain.",
            )
        else:
            amplitude_col.number_input(
                "Stress amplitude",
                min_value=1e-9,
                max_value=1e12,
                format="%.7g",
                key="p_stress_amplitude",
                help="Half the stress range.",
            )
        mean_col.number_input(
            "Mean stress",
            min_value=-1e12,
            max_value=1e12,
            format="%.7g",
            key="p_strain_mean_stress",
            help="Independent measured or assumed mean stress. No mean-strain inference or relaxation model.",
        )
        correction_col.selectbox("Mean-stress correction", METHODS, key="p_correction")
    with analysis_tab:
        st.checkbox("Compare another design", key="p_compare_enabled")
        options = ["Design A", "Design B"] if state.p_compare_enabled else ["Design A"]
        if state.p_selected not in options:
            state.p_selected = "Design A"
        st.selectbox(
            "Displayed design", options, key="p_selected", disabled=not state.p_compare_enabled
        )
        prefix = "a" if state.p_selected == "Design A" else "b"
        st.text_input("Material name", key="p_" + prefix + "_name", max_chars=100)
        a, b, c = st.columns(3)
        for i, key in enumerate(PARAMETERS):
            lo, hi = (
                (-2.0, -1e-4)
                if key in {"b", "c"}
                else (0.001, 1.0)
                if key == "n"
                else (1e-9, 10.0)
                if key == "epsilon_f"
                else (1e-6, 1e12)
            )
            help_text = (
                "Dimensionless strain fraction, not percent."
                if key == "epsilon_f"
                else "Stress units: " + state.p_unit
                if key in {"E", "sigma_f", "K"}
                else "Dimensionless exponent."
            )
            [a, b, c][i % 3].number_input(
                PARAMETERS[key],
                min_value=lo,
                max_value=hi,
                format="%.7g",
                key="p_" + prefix + "_" + key,
                help=help_text,
            )
        a, b = st.columns(2)
        a.selectbox("Chart", ["Strain–life curve", "Cyclic stress–strain"], key="p_plot_view")
        b.checkbox(
            "Show both designs", key="p_show_comparison", disabled=not state.p_compare_enabled
        )
        st.checkbox(
            "Show component curves",
            key="p_show_components",
            help="SWT components are equation terms. Applied elastic/plastic strains are listed separately in results.",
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
                or getattr(state.get("result"), "workspace", None) != "physics_strain"
            ):
                state.result = calculate(settings)
                state.analysis_key = key
            result = state.result
        except (ValueError, KeyError, OverflowError) as exc:
            st.error(str(exc))
        if result is not None:
            design = next(d for d in result.designs if d["label"] == state.p_selected)
            a, b, c = st.columns(3)
            a.metric(
                "Life (cycles)",
                f"{design['life']:,.6g}",
                help=f"{2 * design['life']:,.6g} reversals; two reversals per cycle.",
            )
            b.metric("Elastic strain amplitude", f"{design['elastic_strain'] * 100:.5g}%")
            c.metric("Plastic strain amplitude", f"{design['plastic_strain'] * 100:.5g}%")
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
                    if name not in {"Design", "Material", "Applied correction"}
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
                    "strain-life.json",
                    json.dumps(
                        {"settings": settings, "view": current["view"], "result": pack(result)},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("design-comparison.csv", result.comparison.to_csv(index=False))
                bundle.writestr("material-properties.csv", result.parameters.to_csv(index=False))
                bundle.writestr("chart.html", figure.to_html(include_plotlyjs=True))
                bundle.writestr("assumptions.txt", "\n".join(NOTES))
            st.download_button(
                "Download analysis ↓",
                output.getvalue(),
                "strain-life-analysis.zip",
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
