"""Physics of Failure workspace: fatigue curves, spectra and project reports."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from fatigue import MODELS, NOTES, SETTINGS, calculate, chart, data_frame, fmt, read_csv
from projects import fingerprint, frame_rows
from snapshots import pack
from workflow_ui import section


def update_table(field, key):
    state = st.session_state
    spectrum = field == "spectrum"
    frame = data_frame(state["p_" + field], spectrum)
    payload = state.get(key, {})
    for row, changes in payload.get("edited_rows", {}).items():
        for column, value in changes.items():
            frame.loc[int(row), column] = value
    frame = frame.drop(index=payload.get("deleted_rows", []), errors="ignore")
    if payload.get("added_rows"):
        frame = pd.concat([frame, pd.DataFrame(payload["added_rows"])], ignore_index=True)
    state["p_" + field] = frame_rows(frame)
    state["p_table_revision_" + field] = state.get("p_table_revision_" + field, 0) + 1
    projects.sync_controls()
    projects.persist()


def replace_table(field, rows):
    st.session_state["p_" + field] = deepcopy(rows)
    key = "p_table_revision_" + field
    st.session_state[key] = st.session_state.get(key, 0) + 1
    projects.sync_controls()
    projects.persist()


def table_controls(field, label):
    state = st.session_state
    spectrum = field == "spectrum"
    with section("Import " + label):
        file = st.file_uploader(label + " CSV", type=["csv"], key="p_upload_" + field)
        text = st.text_area(
            "Paste " + label,
            placeholder="Stress,Cycles" + ("" if spectrum else ",Status"),
            key="p_paste_" + field,
            max_chars=500000,
        )
        if st.button("Use " + label, key="p_import_" + field):
            try:
                if file is not None and file.size > 5_000_000:
                    raise ValueError("Use a CSV smaller than 5 MB.")
                incoming = file.getvalue().decode("utf-8-sig") if file is not None else text
                replace_table(field, frame_rows(read_csv(incoming, spectrum)))
                st.rerun()
            except (ValueError, UnicodeDecodeError) as exc:
                st.error(str(exc))
    key = f"p_fatigue_editor_{field}_{projects.active()['id']}_{state.get('p_table_revision_' + field, 0)}"
    config = {
        "Stress": st.column_config.NumberColumn(
            f"Stress amplitude ({state.p_unit})", min_value=1e-12, required=True, format="%.7g"
        ),
        "Cycles": st.column_config.NumberColumn(
            "Cycles per spectrum" if spectrum else "Cycles",
            min_value=1e-12,
            required=True,
            format="%.7g",
        ),
    }
    if not spectrum:
        config["Status"] = st.column_config.SelectboxColumn(
            "Outcome", options=["Failure", "Runout"], required=True
        )
    st.data_editor(
        data_frame(state["p_" + field], spectrum),
        key=key,
        on_change=update_table,
        args=(field, key),
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        column_config=config,
    )
    a, b, c = st.columns([1, 1, 2])
    a.button(
        "Load example",
        key="p_example_" + field,
        on_click=replace_table,
        args=(field, SETTINGS[field]),
        help="Design B uses a synthetic comparison dataset." if field == "b_rows" else None,
    )
    b.button("Clear table", key="p_clear_" + field, on_click=replace_table, args=(field, []))
    c.download_button(
        "Download CSV",
        data_frame(state["p_" + field], spectrum).to_csv(index=False),
        field + ".csv",
        "text/csv",
        key="p_csv_" + field,
    )


def curve_controls(prefix):
    state = st.session_state
    st.text_input("Material name", key="p_" + prefix + "_name", max_chars=100)
    a, b = st.columns(2)
    a.selectbox("Curve source", ["Test data", "Specified curve"], key="p_" + prefix + "_source")
    b.selectbox("S–N model", MODELS, key="p_" + prefix + "_model")
    if state["p_" + prefix + "_source"] == "Specified curve":
        a, b, c = st.columns(3)
        a.number_input(
            "Reference stress amplitude",
            min_value=1e-9,
            max_value=1e12,
            format="%.7g",
            key="p_" + prefix + "_reference_stress",
        )
        b.number_input(
            "Reference life (cycles)",
            min_value=1e-9,
            max_value=1e15,
            format="%.7g",
            key="p_" + prefix + "_reference_cycles",
        )
        loglog = state["p_" + prefix + "_model"] == MODELS[0]
        c.number_input(
            "Basquin exponent b" if loglog else "Stress change per log₁₀ cycle",
            min_value=-1e9,
            max_value=-1e-9,
            format="%.7g",
            key="p_" + prefix + ("_basquin_slope" if loglog else "_semilog_slope"),
            help="S = Sref × (N / Nref)^b" if loglog else "S = Sref + slope × log10(N / Nref)",
        )
        st.caption(
            "Specified curves have no fitted confidence interval. Choose Test data to fit this design’s observations."
        )
    else:
        st.caption(
            "Edit failures and runouts in Fatigue data. Runouts are plotted but excluded from regression."
        )
    a, b, c = st.columns(3)
    a.checkbox("Use endurance limit", key="p_" + prefix + "_limit_enabled")
    b.number_input(
        "Endurance stress amplitude",
        min_value=1e-9,
        max_value=1e12,
        format="%.7g",
        key="p_" + prefix + "_endurance_limit",
        disabled=not state["p_" + prefix + "_limit_enabled"],
    )
    c.number_input(
        "Load multiplier",
        min_value=0.000001,
        max_value=1e6,
        format="%.6g",
        key="p_" + prefix + "_load_factor",
        help="Multiplies the query stress and every spectrum stress for this design; the material curve is unchanged.",
    )


def render():
    state = st.session_state
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Physics of Failure")
    st.caption("Fatigue · stress–life and cumulative damage")
    projects.analysis_details()
    analysis_tab, data_tab, spectrum_tab = st.tabs(["Analysis", "Fatigue data", "Load spectrum"])
    with analysis_tab, section("Analysis setup"):
        unit_col, ratio_col, confidence_col = st.columns(3)
        unit_col.selectbox(
            "Stress unit",
            ["MPa", "GPa", "Pa", "psi", "ksi"],
            key="p_unit",
            help="Labels amplitudes; does not convert values.",
        )
        ratio_col.number_input(
            "Stress ratio R",
            min_value=-1000.0,
            max_value=0.999999,
            format="%.6g",
            key="p_stress_ratio",
            help="Minimum / maximum stress. Use the same R for tests and loads; -1 is fully reversed. No mean-stress correction.",
        )
        confidence_col.selectbox("Confidence level", [90, 95, 99], key="p_confidence")
        query_col, life_col = st.columns(2)
        query_col.number_input(
            "Query stress amplitude",
            min_value=1e-9,
            max_value=1e12,
            format="%.7g",
            key="p_query_stress",
        )
        life_col.number_input(
            "Target life (cycles)",
            min_value=1e-9,
            max_value=1e15,
            format="%.7g",
            key="p_query_cycles",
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
        curve_controls(prefix)
        a, b = st.columns(2)
        a.selectbox("Chart", ["S–N curve", "Damage by block"], key="p_plot_view")
        b.checkbox(
            "Show both designs", key="p_show_comparison", disabled=not state.p_compare_enabled
        )
        a, b = st.columns(2)
        a.checkbox(
            "Test points and runouts",
            key="p_show_points",
            disabled=state.p_plot_view != "S–N curve",
        )
        b.checkbox(
            "Fitted mean confidence interval",
            key="p_show_ci",
            disabled=state.p_plot_view != "S–N curve",
        )
    with data_tab:
        st.markdown("**" + state.p_selected + " · " + state["p_" + prefix + "_name"] + "**")
        if state["p_" + prefix + "_source"] == "Specified curve":
            st.caption(
                "These test rows are retained; this design currently uses the specified curve."
            )
        table_controls(prefix + "_rows", "fatigue tests")
    with spectrum_tab:
        st.caption(
            "One spectrum contains all rows below. Stress values are amplitudes; cycles are counts, not reversals."
        )
        table_controls("spectrum", "load spectrum")
    projects.sync_controls()
    current = projects.active()
    settings = deepcopy(current["settings"])
    key = fingerprint([], settings)
    result = None
    try:
        if (
            state.get("analysis_key") != key
            or getattr(state.get("result"), "workspace", None) != "physics"
        ):
            state.result = calculate(settings)
            state.analysis_key = key
        result = state.result
    except (ValueError, KeyError, OverflowError) as exc:
        with analysis_tab:
            st.error(str(exc))
    if result is not None:
        with analysis_tab:
            curve = next(c for c in result.curves if c["label"] == state.p_selected)
            a, b, c = st.columns(3)
            a.metric(
                "Life at query (cycles)",
                fmt(curve["query_life"]),
                help=f"Applied stress amplitude: {curve['query_amplitude']:.6g} {settings['unit']}",
            )
            b.metric(
                "Damage / spectrum",
                f"{curve['damage']:.6g}",
                help="D = Σ(n/N). A damage index, not failure probability.",
            )
            c.metric("Spectrum repeats to D=1", fmt(curve["repetitions"]))
            chart_tab, damage_tab = st.tabs(["Chart", "Damage by load block"])
            with chart_tab:
                figure = chart(result, **current["view"])
                st.plotly_chart(figure, width="stretch", config={"displaylogo": False})
            for notice in result.notices:
                st.caption(notice)
            st.dataframe(result.comparison, hide_index=True, width="stretch")
            with damage_tab:
                st.dataframe(result.damage, hide_index=True, width="stretch")
            with st.expander("Parameters & assumptions"):
                for c in result.curves:
                    st.write(f"{c['label']} · {c['name']} · {c['model']} · slope {c['slope']:.6g}")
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
                    "fatigue.json",
                    json.dumps(
                        {"settings": settings, "view": current["view"], "result": pack(result)},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("design-comparison.csv", result.comparison.to_csv(index=False))
                bundle.writestr("damage.csv", result.damage.to_csv(index=False))
                bundle.writestr(
                    "load-spectrum.csv", data_frame(result.spectrum, True).to_csv(index=False)
                )
                for c in result.curves:
                    bundle.writestr(
                        c["label"] + "-tests.csv", data_frame(c["rows"]).to_csv(index=False)
                    )
                bundle.writestr("chart.html", figure.to_html(include_plotlyjs=True))
                bundle.writestr("assumptions.txt", "\n".join(NOTES))
            st.download_button(
                "Download analysis ↓", output.getvalue(), "fatigue-analysis.zip", "application/zip"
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
