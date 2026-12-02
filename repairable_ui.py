"""Repairable-system histories, growth results, and shared local project workflow."""

import io
import json
import zipfile

import pandas as pd
import streamlit as st

import project_ui as projects
from projects import fingerprint, frame_rows
from repairable import (
    COLUMNS,
    analyze,
    chart,
    data_frame,
    example,
    predictions,
    result_notes,
    validate_data,
)
from snapshots import pack
from workflow_ui import section


def replace_data(data, name):
    state = st.session_state
    state.data = data_frame(data)
    projects.dataset().update(name=name, rows=frame_rows(state.data))
    state.p_dataset_name = name
    state.source = name
    state.revision += 1
    state.pop("analysis_key", None)
    projects.sync_controls()
    projects.persist()


def render():
    state = st.session_state
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Repairable Systems")
    projects.analysis_details()
    result_tab, data_tab = st.tabs(["Analysis", "Your data"])
    with result_tab, section("Analysis setup"):
        unit_col, confidence_col = st.columns(2)
        unit_col.selectbox(
            "Time unit",
            ["hours", "cycles", "days", "months", "years"],
            key="p_unit",
            disabled=bool(projects.dataset().get("metadata")),
            help="Labels cumulative operating age; changing this does not convert data.",
        )
        confidence_col.selectbox("Confidence level", [90, 95, 99], key="p_confidence")
        from repairable_methods import METHODS

        model_col, scope_col = st.columns(2)
        model_col.selectbox("Growth model", METHODS, key="p_growth_method")
        systems = (
            list(state.data.System.dropna().astype(str).unique()) if "System" in state.data else []
        )
        scopes = ["All systems", *systems]
        if state.p_history_scope not in scopes:
            state.p_history_scope = "All systems"
        if (
            state.p_growth_method == "Duane regression"
            and state.p_history_scope == "All systems"
            and systems
        ):
            state.p_history_scope = systems[0]
        scope_col.selectbox(
            "History scope",
            scopes,
            key="p_history_scope",
            help="Duane requires one system. Other methods can use comparable systems together.",
        )
        run = st.button("Run analysis →", type="primary", width="stretch")
    with data_tab:
        projects.data_source()
        with section("Import data"):
            upload, paste = st.tabs(["Upload CSV", "Paste table"])
            with upload:
                file = st.file_uploader("History CSV", type=["csv"])
                if file:
                    try:
                        if file.size > 5_000_000:
                            raise ValueError("Use a CSV smaller than 5 MB.")
                        incoming = pd.read_csv(file, sep=None, engine="python", dtype=str)
                        columns = list(incoming.columns)
                        if len(columns) < 3 or len(incoming) > 10000:
                            raise ValueError("Use at least three columns and at most 10,000 rows.")
                        mapped = {}
                        for i, column in enumerate(COLUMNS):
                            mapped[column] = st.selectbox(
                                column + " column",
                                columns,
                                index=columns.index(column) if column in columns else i,
                                key="repair_import_" + column,
                            )
                        if st.button("Use imported history"):
                            if len(set(mapped.values())) != 3:
                                raise ValueError("Select a different source column for each field.")
                            frame = pd.DataFrame(
                                {key: incoming[value] for key, value in mapped.items()}
                            )
                            replace_data(validate_data(frame), file.name)
                            st.rerun()
                    except (ValueError, pd.errors.ParserError) as exc:
                        st.error(str(exc))
            with paste:
                text = st.text_area(
                    "History table",
                    placeholder="System,Time,Status\nS1,100,Failure\nS1,250,End",
                    help="Include System, Time, Status headers. Status is Failure or End.",
                    max_chars=500000,
                )
                if st.button("Use pasted history"):
                    try:
                        frame = pd.read_csv(io.StringIO(text), sep=None, engine="python", dtype=str)
                        replace_data(validate_data(frame), "Pasted history")
                        st.rerun()
                    except (ValueError, pd.errors.ParserError) as exc:
                        st.error(str(exc))
        a, b, _ = st.columns([1, 1, 3])
        if a.button("Load example"):
            replace_data(example(), "Example · recurring failures")
            state.auto_initial_fit = True
            st.rerun()
        if b.button("Clear data"):
            replace_data(data_frame([]), "New history")
            st.rerun()
        st.caption(
            "One row per failure, plus one End row per system. Times are cumulative operating ages."
        )
        edited = st.data_editor(
            state.data,
            key=f"editor_{state.revision}",
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            column_config={
                "System": st.column_config.TextColumn("System", required=True),
                "Time": st.column_config.NumberColumn(
                    f"Age ({state.p_unit})", min_value=1e-9, required=True, format="%.8g"
                ),
                "Status": st.column_config.SelectboxColumn(
                    "Event", options=["Failure", "End"], required=True
                ),
            },
        )
        projects.dataset()["rows"] = frame_rows(edited)
        st.download_button(
            "Download history CSV", edited.to_csv(index=False), "repairable-history.csv", "text/csv"
        )
    projects.sync_controls()
    current = projects.active()
    settings = dict(current["settings"])
    valid, error = None, None
    try:
        valid = validate_data(edited)
    except ValueError as exc:
        error = str(exc)
    key = fingerprint(frame_rows(valid if valid is not None else edited), settings)
    initial = state.pop("auto_initial_fit", False)
    with result_tab:
        if run or initial:
            if error:
                st.error(error)
            else:
                try:
                    with st.spinner("Analyzing histories…"):
                        state.result = analyze(
                            valid,
                            settings["confidence"],
                            settings["growth_method"],
                            settings["history_scope"],
                        )
                        state.analysis_key = key
                except ValueError as exc:
                    st.error(str(exc))
        fresh = (
            valid is not None
            and state.get("analysis_key") == key
            and getattr(state.get("result"), "workspace", None) == "repairable"
        )
        if fresh:
            result = state.result
            a, b, c = st.columns(3)
            a.metric("Systems", f"{len(result.systems):,}")
            b.metric("Recurring failures", f"{int(result.systems.Failures.sum()):,}")
            c.metric("Trend", result.model["trend"] if result.model else "Unavailable")
            if result.model:
                a, b, c = st.columns(3)
                a.metric(
                    "Growth β",
                    f"{result.model['beta']:.3g}",
                    help="Below 1: decreasing failure intensity. Above 1: increasing. The trend decision uses the confidence interval where available; otherwise it is a point estimate.",
                )
                if result.model.get("beta_lower") is not None:
                    a.caption(
                        f"{result.confidence:.0%} CI: {result.model['beta_lower']:.3g}–{result.model['beta_upper']:.3g}"
                    )
                rate = predictions(
                    result.model, [result.model["reference"]], result.confidence, intensity=True
                )[0][0]
                b.metric(
                    "Latest failure intensity",
                    f"{rate:.4g}",
                    help=f"Expected failures per {settings['unit']} per system, at the latest observation end.",
                )
                c.metric(
                    "Latest instantaneous MTBF",
                    f"{1 / rate:,.4g} {settings['unit']}",
                    help="Reciprocal of the fitted failure intensity at the latest observation end. It is not a constant-rate or lifetime mean.",
                )
            chart_tab, estimates_tab, diagnostics_tab = st.tabs(
                ["Chart", "Estimates & trends", "Diagnostic values"]
            )
            with chart_tab:
                from repairable_methods import PLOTS, target_plan

                st.selectbox("Chart", PLOTS, key="p_plot_view")
                from repairable_diagnostics import NOTES as diagnostic_notes
                from repairable_diagnostics import VIEWS as DIAGNOSTIC_VIEWS
                from repairable_diagnostics import tables as diagnostic_tables

                diagnostic = state.p_plot_view in DIAGNOSTIC_VIEWS
                if diagnostic:
                    scopes = ["All systems", *result.systems.System.tolist()]
                    if state.p_diagnostic_system not in scopes:
                        state.p_diagnostic_system = "All systems"
                    st.selectbox("Diagnostic system", scopes, key="p_diagnostic_system")
                    st.caption("Visual fit checks · fitted parameters · no pass/fail threshold")
                if not diagnostic:
                    a, b, c = st.columns(3)
                    a.checkbox(
                        "Observed MCF",
                        key="p_show_mcf",
                        disabled=state.p_plot_view != "Cumulative failures",
                    )
                    b.checkbox(
                        "MCF confidence interval",
                        key="p_show_mcf_ci",
                        disabled=not state.p_show_mcf
                        or state.p_plot_view != "Cumulative failures"
                        or len(result.systems) < 2,
                    )
                    c.checkbox(
                        "Fitted confidence interval",
                        key="p_show_fitted_ci",
                        disabled=result.model is None or result.model.get("covariance") is None,
                    )
                    st.checkbox("Constant-rate alternative (HPP)", key="p_show_hpp")
                    st.number_input(
                        "Plot through × observation end",
                        min_value=1.0,
                        max_value=100.0,
                        step=1.0,
                        key="p_forecast_multiple",
                        help="Values above 1 show extrapolated fitted curves. Observed points stop at recorded ends.",
                    )
                    with estimates_tab:
                        st.dataframe(result.trends, hide_index=True, width="stretch")
                    st.checkbox("Plan to an MTBF target", key="p_target_enabled")
                    if state.p_target_enabled:
                        a, b = st.columns(2)
                        a.selectbox(
                            "MTBF definition", ["Instantaneous", "Cumulative"], key="p_target_kind"
                        )
                        b.number_input(
                            "Target MTBF",
                            min_value=1e-9,
                            max_value=1e15,
                            format="%.7g",
                            key="p_target_mtbf",
                        )
                        target = target_plan(result, state.p_target_mtbf, state.p_target_kind)
                        st.caption(target["Status"])
                        a, b = st.columns(2)
                        a.metric(
                            "Target operating age",
                            f"{target['Target age']:,.6g}"
                            if target["Target age"] is not None
                            else "Not reached",
                            help=settings["unit"],
                        )
                        b.metric(
                            "Additional operating time",
                            f"{target['Additional operating time']:,.6g}"
                            if target["Additional operating time"] is not None
                            else "—",
                            help=settings["unit"],
                        )
                projects.sync_controls()
                figure = chart(result, settings["unit"], **current["view"])
                st.plotly_chart(figure, width="stretch", config={"displaylogo": False})
            if diagnostic:
                try:
                    counts, events, diags = diagnostic_tables(result, state.p_diagnostic_system)
                    for notice in diags:
                        st.caption(notice)
                    with diagnostics_tab:
                        st.dataframe(counts, hide_index=True, width="stretch")
                        st.dataframe(events, hide_index=True, width="stretch")
                    with st.expander("Reading these diagnostics"):
                        for note in diagnostic_notes:
                            st.write(note)
                except ValueError as exc:
                    st.warning(str(exc))
            if not diagnostic:
                with diagnostics_tab:
                    st.caption("Select a Diagnostics chart to inspect its values.")
            for notice in result.notices:
                st.warning(notice)
            with estimates_tab:
                st.dataframe(result.parameters, hide_index=True, width="stretch")
                st.dataframe(result.mcf, hide_index=True, width="stretch")
                st.dataframe(result.systems, hide_index=True, width="stretch")
            with st.expander("Assumptions"):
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
                snapshot = projects.capture_run(result, valid, settings, current["view"])
                previous = current["last_run_id"]
                current["last_run_id"] = snapshot["id"]
                if not projects.persist(run=snapshot):
                    current["last_run_id"] = previous
            archive = io.BytesIO()
            if current["last_run_id"] and not state.get("save_error") and result.model:
                from mission_workspace_ui import handoff

                handoff(projects.store().get_run(current["last_run_id"]), key="repairable_mission")
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr(
                    "analysis.json",
                    json.dumps(
                        {"settings": settings, "view": current["view"], "result": pack(result)},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("histories.csv", valid.to_csv(index=False))
                bundle.writestr("mcf.csv", result.mcf.to_csv(index=False))
                bundle.writestr("parameters.csv", result.parameters.to_csv(index=False))
                bundle.writestr("systems.csv", result.systems.to_csv(index=False))
                bundle.writestr("chart.html", figure.to_html(include_plotlyjs=True))
                bundle.writestr("trend-tests.csv", result.trends.to_csv(index=False))
                bundle.writestr("interarrival-times.csv", result.events.to_csv(index=False))
                if state.p_target_enabled:
                    bundle.writestr(
                        "mtbf-target.json",
                        json.dumps(
                            target_plan(result, state.p_target_mtbf, state.p_target_kind),
                            indent=2,
                            allow_nan=False,
                        ),
                    )
                try:
                    counts, events, diagnostic_notices = diagnostic_tables(result)
                    bundle.writestr("diagnostic-counts.csv", counts.to_csv(index=False))
                    bundle.writestr("diagnostic-events.csv", events.to_csv(index=False))
                    bundle.writestr(
                        "diagnostic-notes.txt", "\n".join(diagnostic_notices + diagnostic_notes)
                    )
                except ValueError as exc:
                    bundle.writestr("diagnostic-notes.txt", str(exc))
                bundle.writestr("README.txt", "\n".join(result_notes(result)))
            st.download_button(
                "Download analysis ↓",
                archive.getvalue(),
                "repairable-analysis.zip",
                "application/zip",
            )
        else:
            st.info(error or "Run analysis to update results for these histories and settings.")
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
