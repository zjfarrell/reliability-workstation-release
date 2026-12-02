"""Independent load/capacity design comparisons with shared project persistence."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from explorer_ui import scenario_controls
from projects import fingerprint
from snapshots import pack
from stress_strength import NOTES, ROLES, calculate, chart, probability_label, saved_sources
from workflow_ui import section


def load_source(source, prefix):
    state = st.session_state
    state["p_" + prefix + "_model"] = source["model"]
    bank = deepcopy(state["p_" + prefix + "_parameters"])
    bank[source["model"]] = deepcopy(source["parameters"])
    state["p_" + prefix + "_parameters"] = bank
    state["p_" + prefix + "_source"] = deepcopy(source)
    if prefix in {"u", "v"}:
        state.p_compare_enabled = True
    state.p_selected = "Design B" if prefix in {"u", "v"} else "Design A"
    for key in list(state):
        if key.startswith("p_" + prefix + "_param_"):
            del state[key]


def detach(prefix):
    st.session_state["p_" + prefix + "_source"] = None


def role_controls(prefix):
    scenario_controls(prefix, ROLES[prefix])
    source = st.session_state["p_" + prefix + "_source"]
    if source:
        st.button(
            "Detach " + ROLES[prefix] + " source",
            on_click=detach,
            args=(prefix,),
            help="Keeps numeric values and removes the source link. Review and convert parameters before relabeling units; previous saved runs retain their provenance.",
        )


def render():
    state = st.session_state
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Stress–Strength")
    projects.analysis_details()
    analysis_tab = st.container()
    with analysis_tab, section("Analysis setup"):
        st.text_input(
            "Shared unit",
            key="p_unit",
            max_chars=40,
            help="Both distributions must describe the same quantity in the same unit, e.g. MPa, N, V, or fraction. Relabeling does not convert parameters.",
        )
    with analysis_tab:
        with section("Start from a saved model"):
            sources = saved_sources(projects.store().runs())
            if sources:
                from model_library_ui import model_picker

                chosen = model_picker(
                    "Model source",
                    sources,
                    next(iter(sources)),
                    "stress_source_" + projects.active()["id"],
                )
                prefix = st.selectbox("Load into", list(ROLES), format_func=ROLES.get)
                source = sources[chosen]
                compatible = source["unit"] == state.p_unit.strip()
                st.caption("Saved unit: " + source["unit"])
                if not compatible:
                    st.caption(
                        "Set the shared unit to " + source["unit"] + " before loading these values."
                    )
                st.button(
                    "Use saved parameters",
                    on_click=load_source,
                    args=(source, prefix),
                    disabled=not compatible,
                )
            else:
                st.caption(
                    "Save a standard Life Data fit or an Explorer scenario to use its parameters here."
                )
            st.caption(
                "Use models whose measurements represent the selected load or capacity. Copies point estimates; uncertainty is excluded."
            )
        st.checkbox("Compare another design", key="p_compare_enabled")
        options = ["Design A", "Design B"] if state.p_compare_enabled else ["Design A"]
        if state.p_selected not in options:
            state.p_selected = "Design A"
        a, b = st.columns(2)
        a.selectbox(
            "Displayed design", options, key="p_selected", disabled=not state.p_compare_enabled
        )
        b.selectbox("Chart", ["Distribution overlap", "Failure contribution"], key="p_plot_view")
        prefixes = ("s", "t") if state.p_selected == "Design A" else ("u", "v")
        a, b = st.columns(2)
        with a:
            role_controls(prefixes[0])
        with b:
            role_controls(prefixes[1])
        st.checkbox(
            "Shade density overlap",
            key="p_show_overlap",
            disabled=state.p_plot_view != "Distribution overlap",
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
                or getattr(state.get("result"), "workspace", None) != "stress_strength"
            ):
                state.result = calculate(settings)
                state.analysis_key = key
            result = state.result
        except (ValueError, KeyError) as exc:
            st.error(str(exc))
        if result is not None:
            design = next(d for d in result.designs if d["label"] == state.p_selected)
            a, b, c = st.columns(3)
            a.metric(
                "Probability of failure",
                probability_label(
                    design["failure"], design["resolution"], complement=design["reliability"]
                ),
            )
            b.metric(
                "Reliability",
                probability_label(
                    design["reliability"], design["resolution"], complement=design["failure"]
                ),
            )
            c.metric(
                "Failures per million",
                probability_label(
                    design["failure"], design["resolution"], 1e6, "", design["reliability"]
                ),
            )
            chart_tab, table_tab = st.tabs(["Chart", "Parameters"])
            with chart_tab:
                figure = chart(result, settings["unit"], **current["view"])
                st.plotly_chart(figure, width="stretch", config={"displaylogo": False})
            st.caption(
                "Independent load and capacity · failure means stress > strength. Shading shows density overlap, not failure probability."
                if state.p_plot_view == "Distribution overlap"
                else "The full area under the contribution curve equals P(stress > strength). The display shows the central distribution range."
            )
            if settings["compare_enabled"]:
                st.dataframe(result.comparison, hide_index=True, width="stretch")
            for notice in result.notices:
                if "below numerical resolution" in notice:
                    st.warning(notice)
            with table_tab:
                st.dataframe(result.parameters, hide_index=True, width="stretch")
                st.write(design["method"])
                if design["resolution"] > 0:
                    st.caption(
                        f"Numerical resolution: ~{design['resolution']:.3g} in probability; not a confidence interval."
                    )
            with st.expander("Assumptions & sources"):
                for note in result.notices + NOTES:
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
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr(
                    "stress-strength.json",
                    json.dumps(
                        {"settings": settings, "view": current["view"], "result": pack(result)},
                        indent=2,
                        allow_nan=False,
                    ),
                )
                bundle.writestr("design-comparison.csv", result.comparison.to_csv(index=False))
                bundle.writestr("parameters.csv", result.parameters.to_csv(index=False))
                bundle.writestr("chart.html", figure.to_html(include_plotlyjs=True))
                bundle.writestr("README.txt", "\n".join(NOTES))
            st.download_button(
                "Download analysis ↓", archive.getvalue(), "stress-strength.zip", "application/zip"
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
