"""Maintenance planning within Repairable Systems."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from maintenance import calculate, chart, notes, saved_sources
from projects import fingerprint
from snapshots import pack

MANUAL = "Specified Weibull parameters"


def source_controls():
    state = st.session_state
    sources = saved_sources(projects.store().runs())
    pinned = state.p_maintenance_source
    if pinned:
        sources[pinned["run_id"]] = pinned
    selected = pinned["run_id"] if pinned else MANUAL
    if "choose_maintenance_source" not in state:
        state.choose_maintenance_source = selected
    from model_library_ui import model_picker, source_actions

    choice = model_picker("Model source", sources, selected, "choose_maintenance_source", MANUAL)
    if choice != selected:
        source = deepcopy(sources.get(choice))
        state.p_maintenance_source = source
        if source:
            # A unit change cannot silently reinterpret a previously entered age.
            state.p_current_interval = (
                source["alpha"] if state.p_unit != source["unit"] else state.p_current_interval
            )
            state.p_unit = source["unit"]
    st.caption("Compatible: Life Data Weibull 2P fits.")
    if state.p_maintenance_source:
        p = state.p_maintenance_source
        st.caption(
            f"Pinned Weibull fit · scale {p['alpha']:,.6g} {p['unit']} · shape {p['beta']:.6g}"
        )
        source_actions(p)
    else:
        a, b = st.columns(2)
        a.number_input(
            "Weibull scale (α)", min_value=1e-9, max_value=1e15, format="%.7g", key="p_alpha"
        )
        b.number_input(
            "Weibull shape (β)", min_value=0.1, max_value=100.0, format="%.7g", key="p_beta"
        )


def minimal_controls():
    from minimal_repair import saved_sources

    state = st.session_state
    sources = saved_sources(projects.store().runs())
    pinned = state.p_minimal_source
    manual = "Specified power-law parameters"
    if pinned:
        sources[pinned["run_id"]] = pinned
    selected = pinned["run_id"] if pinned else manual
    if state.get("choose_minimal_source") not in [manual, *sources]:
        state.choose_minimal_source = selected
    from model_library_ui import model_picker

    choice = model_picker("Model source", sources, selected, "choose_minimal_source", manual)
    st.caption("Compatible: saved repairable-system power-law fits.")
    if choice != selected:
        source = deepcopy(sources.get(choice))
        state.p_minimal_source = source
        if source:
            if state.p_minimal_unit != source["unit"]:
                state.p_minimal_interval = source["alpha"]
            state.p_minimal_unit = source["unit"]
    if state.p_minimal_source:
        p = state.p_minimal_source
        st.caption(
            f"Pinned {p['model']} · characteristic age {p['alpha']:,.6g} {p['unit']} · exponent {p['beta']:.6g}"
        )
        from model_library_ui import source_actions

        source_actions(p, "minimal", widget_key="minimal_source")
    else:
        a, b = st.columns(2)
        a.number_input(
            "Characteristic age (η)",
            min_value=1e-9,
            max_value=1e15,
            format="%.7g",
            key="p_minimal_alpha",
            help="Age at which the expected cumulative failure count equals one.",
        )
        b.number_input(
            "Power-law exponent (β)",
            min_value=0.1,
            max_value=100.0,
            format="%.7g",
            key="p_minimal_beta",
        )
    a, b = st.columns(2)
    a.selectbox(
        "Operating time unit",
        list(
            dict.fromkeys(
                ["hours", "cycles", "days", "months", "years", "missions", state.p_minimal_unit]
            )
        ),
        key="p_minimal_unit",
        disabled=state.p_minimal_source is not None,
    )
    b.text_input("Currency / cost unit", key="p_currency", max_chars=20)
    a, b, c = st.columns(3)
    a.number_input(
        "Scheduled replacement cost",
        min_value=1e-9,
        max_value=1e15,
        format="%.7g",
        key="p_minimal_scheduled_cost",
    )
    b.number_input(
        "Minimal repair cost per failure",
        min_value=1e-9,
        max_value=1e15,
        format="%.7g",
        key="p_minimal_repair_cost",
    )
    c.number_input(
        "Current scheduled interval",
        min_value=1e-9,
        max_value=1e15,
        format="%.7g",
        key="p_minimal_interval",
    )
    st.caption("Failures: as good as old · scheduled replacement: as good as new")


def render():
    state = st.session_state
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Maintenance Planning")
    projects.analysis_details()
    analysis_tab = st.container()
    with analysis_tab:
        from minimal_repair import POLICY

        st.selectbox("Maintenance policy", ["Age replacement", POLICY], key="p_maintenance_policy")
        if state.p_maintenance_policy == POLICY:
            minimal_controls()
        else:
            source_controls()
            a, b = st.columns(2)
            units = list(
                dict.fromkeys(
                    ["hours", "cycles", "days", "months", "years", "missions", state.p_unit]
                )
            )
            a.selectbox(
                "Operating time unit",
                units,
                key="p_unit",
                disabled=state.p_maintenance_source is not None,
                help="Labels manual scale and replacement ages; does not convert them. Saved fits retain their original unit.",
            )
            b.text_input("Currency / cost unit", key="p_currency", max_chars=20)
            a, b, c = st.columns(3)
            a.number_input(
                "Preventive replacement cost",
                min_value=1e-9,
                max_value=1e15,
                format="%.7g",
                key="p_preventive_cost",
                help="Total planned cost: parts, labor and monetized downtime.",
            )
            b.number_input(
                "Corrective replacement cost",
                min_value=1e-9,
                max_value=1e15,
                format="%.7g",
                key="p_corrective_cost",
                help="Total failure cost, including replacement and consequences of failure.",
            )
            c.number_input(
                "Current replacement interval",
                min_value=1e-9,
                max_value=1e15,
                format="%.7g",
                key="p_current_interval",
                help="Operating age in " + state.p_unit + ". Age resets after every replacement.",
            )
            st.caption(
                "Age replacement · both preventive and corrective replacement restore as good as new"
            )
    projects.sync_controls()
    current = projects.active()
    s = deepcopy(current["settings"])
    key = fingerprint([], s)
    with analysis_tab:
        result = None
        try:
            if (
                state.get("analysis_key") != key
                or getattr(state.get("result"), "workspace", None) != "maintenance"
            ):
                state.result = calculate(s)
                state.analysis_key = key
            result = state.result
        except (ValueError, KeyError, OverflowError) as exc:
            st.error(str(exc))
        if result:
            minimal = result.policy != "Age replacement"
            a, b, c = st.columns(3)
            a.metric(
                "Recommended interval",
                f"{result.optimal_interval:,.6g}"
                if result.optimal_interval is not None
                else "No finite optimum"
                if minimal
                else "Run to failure",
                help=result.unit + "; continuous, unconstrained optimum for a new item.",
            )
            b.metric(
                (
                    "Limiting cost / "
                    if minimal and result.optimal_interval is None
                    else "Minimum cost / "
                )
                + result.unit,
                f"{result.optimal_rate:,.6g}",
                help=result.currency + " per operating " + result.unit,
            )
            c.metric(
                "Saving vs current interval" if minimal else "Saving vs run to failure",
                f"{result.savings_percent:.2f}%",
            )
            chart_tab, table_tab = st.tabs(["Chart", "Cycle costs"])
            with chart_tab:
                figure = chart(result)
                st.plotly_chart(figure, width="stretch", config={"displaylogo": False})
            for notice in result.notices:
                st.caption(notice)
            if minimal and result.run_to_failure_rate is None:
                st.caption("No scheduled renewal: unbounded long-run cost rate under this model.")
            # Compact primary comparison; full renewal-cycle details stay optional.
            st.dataframe(
                result.comparison.iloc[:, :3],
                hide_index=True,
                width="stretch",
                column_config={
                    "Replacement age": st.column_config.NumberColumn(
                        "Replacement age (" + result.unit + ")", format="%.6g"
                    )
                },
            )
            with table_tab:
                st.dataframe(result.comparison, hide_index=True, width="stretch")
            with st.expander("Source & assumptions"):
                if result.source:
                    p = result.source
                    st.write(p["analysis_name"] + " · " + p["model"])
                    st.caption("Saved " + p["saved_at"] + " · Run " + p["run_id"])
                for note in notes(result):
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
                snapshot = projects.capture_run(result, pd.DataFrame(), s, current["view"])
                previous = current["last_run_id"]
                current["last_run_id"] = snapshot["id"]
                if not projects.persist(run=snapshot):
                    current["last_run_id"] = previous
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr(
                    "maintenance-plan.json",
                    json.dumps(
                        {"settings": s, "view": current["view"], "result": pack(result)},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("policy-comparison.csv", result.comparison.to_csv(index=False))
                bundle.writestr("cost-curve.csv", result.curve.to_csv(index=False))
                bundle.writestr("chart.html", figure.to_html(include_plotlyjs=True))
                bundle.writestr("assumptions.txt", "\n".join(notes(result)))
            st.download_button(
                "Download maintenance plan ↓",
                output.getvalue(),
                "maintenance-plan.zip",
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
