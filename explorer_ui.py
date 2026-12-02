"""Two fixed-parameter scenarios and reproducible sampling in local projects."""

import io
import json
import zipfile
from copy import deepcopy

import pandas as pd
import streamlit as st

import project_ui as projects
from explorer import (
    DEFAULT_PARAMETERS,
    MODEL_SPECS,
    NOTES,
    PARAMETER_LABELS,
    PLOTS,
    STANDARD_MODELS,
    calculate,
    chart,
    saved_sources,
    transfer_to_life,
)
from projects import fingerprint
from snapshots import pack
from workflow_ui import section


def scenario_controls(prefix, label):
    state = st.session_state
    st.markdown("**" + label + "**")
    name = st.selectbox(label + " distribution", STANDARD_MODELS, key="p_" + prefix + "_model")
    family = MODEL_SPECS[name].family
    bank = deepcopy(state["p_" + prefix + "_parameters"])
    values = bank[name]
    for parameter in DEFAULT_PARAMETERS[name]:
        key = "p_" + prefix + "_param_" + name + "_" + parameter
        # Resend retained values when conditional controls remount. Otherwise
        # the browser can initialize them at number_input's minimum and send
        # those defaults back, overwriting the saved parameter bank.
        state[key] = state.get(key, float(values[parameter]))
        label_text = PARAMETER_LABELS[parameter]
        if family == "Beta" and parameter == "alpha":
            label_text = "Shape α"
        if family == "Lognormal" and parameter in {"mu", "sigma"}:
            label_text = "Log-location μ" if parameter == "mu" else "Log-spread σ"
        positive = parameter in {"alpha", "beta", "sigma", "Lambda"}
        lower, upper = (
            (1e-9, 1e12)
            if positive
            else (-700.0, 700.0)
            if family == "Lognormal" and parameter == "mu"
            else (-1e12, 1e12)
        )
        values[parameter] = st.number_input(
            label + " · " + label_text, min_value=lower, max_value=upper, format="%.8g", key=key
        )
    state["p_" + prefix + "_parameters"] = bank
    if family == "Gumbel":
        st.caption("Minimum extreme-value convention")
    if family == "Beta":
        st.caption("Dimensionless values between 0 and 1")
    source = state.get("p_" + prefix + "_source")
    if source:
        from model_library_ui import copied_source

        copied_source(
            source,
            "open_scenario_source_" + prefix,
            prefix=prefix,
            modified=source["model"] != name
            or source["parameters"] != values
            or source["unit"] != state.p_unit,
        )


def load_source(source, prefix):
    # Callbacks apply all copied inputs together, before widgets render again.
    state = st.session_state
    state["p_" + prefix + "_model"] = source["model"]
    bank = deepcopy(state["p_" + prefix + "_parameters"])
    bank[source["model"]] = deepcopy(source["parameters"])
    state["p_" + prefix + "_parameters"] = bank
    state["p_" + prefix + "_source"] = deepcopy(source)
    state.p_unit = source["unit"]
    if prefix == "c":
        state.p_compare_enabled = True
    for key in list(state):
        if key.startswith("p_" + prefix + "_param_"):
            del state[key]


def render():
    state = st.session_state
    with st.sidebar:
        saved = projects.sidebar()
    st.title("Distribution Explorer")
    projects.analysis_details()
    explore_tab, simulate_tab = st.tabs(["Explore", "Simulate"])
    with explore_tab, section("Analysis setup"):
        unit_col, target_col, age_col = st.columns(3)
        unit_col.selectbox(
            "Unit",
            ["hours", "cycles", "days", "months", "years", "fraction"],
            key="p_unit",
            help="Labels values; changing the unit does not convert parameters.",
        )
        target_col.number_input(
            "Target value",
            min_value=0.0,
            max_value=1e15,
            format="%.8g",
            key="p_target",
            help="Evaluate survival probability at this value.",
        )
        age_col.number_input(
            "Already survived",
            min_value=0.0,
            max_value=1e15,
            format="%.8g",
            key="p_age",
            help="Age used for conditional mean remaining life.",
        )
        st.text_input(
            "Failure percentiles (%)",
            key="p_life_percentiles",
            help="For example: 10, 50, 90. B10 is the value at which 10% have failed.",
        )
    with explore_tab:
        with section("Start from a saved fit"):
            sources = saved_sources(projects.store().runs())
            if sources:
                from model_library_ui import model_picker

                chosen = model_picker(
                    "Model source",
                    sources,
                    next(iter(sources)),
                    "explorer_source_" + projects.active()["id"],
                )
                destination = st.selectbox("Load into", ["Scenario A", "Scenario B"])
                st.button(
                    "Use saved parameters",
                    on_click=load_source,
                    args=(sources[chosen], "e" if destination == "Scenario A" else "c"),
                )
            else:
                st.caption("Run a standard Life Data fit to make it available here.")
            st.caption(
                "Copies point estimates from standard Life Data models. Source versions remain recorded; parameter uncertainty is not included."
            )
        st.checkbox("Compare a second scenario", key="p_compare_enabled")
        if state.p_compare_enabled:
            a, b = st.columns(2)
            with a:
                scenario_controls("e", "Scenario A")
            with b:
                scenario_controls("c", "Scenario B")
        else:
            scenario_controls("e", "Scenario A")
        st.selectbox("Chart", PLOTS, key="p_plot_view")
    with simulate_tab:
        a, b = st.columns(2)
        a.number_input("Sample size", min_value=1, max_value=10000, step=10, key="p_sample_size")
        b.number_input("Random seed", min_value=0, max_value=2**32 - 1, step=1, key="p_seed")
        st.checkbox("Right censor at a fixed time", key="p_censor_enabled")
        st.number_input(
            "Observation end",
            min_value=1e-9,
            max_value=1e15,
            format="%.8g",
            key="p_censor_time",
            disabled=not state.p_censor_enabled,
        )
    projects.sync_controls()
    current = projects.active()
    settings = deepcopy(current["settings"])
    key = fingerprint([], settings)
    result = None
    try:
        if (
            state.get("analysis_key") != key
            or getattr(state.get("result"), "workspace", None) != "explorer"
        ):
            state.result = calculate(settings)
            state.analysis_key = key
        result = state.result
    except (ValueError, KeyError) as exc:
        with explore_tab:
            st.error(str(exc))
        with simulate_tab:
            st.info("Correct the scenario inputs before generating a sample.")
    if result is not None:
        with explore_tab:
            chart_tab, table_tab = st.tabs(["Chart", "Life percentiles"])
            with chart_tab:
                figure = chart(result, settings["unit"], **current["view"])
                st.plotly_chart(figure, width="stretch", config={"displaylogo": False})
            st.dataframe(result.comparison, hide_index=True, width="stretch")
            st.caption(
                f"Point estimates · reliability at {settings['target']:g} · remaining life after {settings['age']:g} · {settings['unit']}"
            )
            with table_tab:
                st.dataframe(result.quantiles, hide_index=True, width="stretch")
            with st.expander("Assumptions & sources"):
                for note in result.notices + NOTES:
                    st.write(note)
        last = projects.store().get_run(current["last_run_id"]) if current["last_run_id"] else None
        if (
            last is None
            or last["fingerprint"] != key
            or last["view"] != current["view"]
            or last["notes"] != current["notes"]
            or last["analysis_name"] != current["name"]
        ):
            snapshot = projects.capture_run(result, pd.DataFrame(), settings, current["view"])
            previous = current["last_run_id"]
            current["last_run_id"] = snapshot["id"]
            if not projects.persist(run=snapshot):
                current["last_run_id"] = previous
        with simulate_tab:
            failed = int((result.sample.Status == "Failed").sum())
            a, b = st.columns(2)
            a.metric("Simulated failures", failed)
            b.metric("Right censored", len(result.sample) - failed)
            st.caption(
                f"Synthetic sample · Scenario A / {settings['e_model']} · seed {settings['seed']}"
            )
            st.dataframe(result.sample, hide_index=True, width="stretch")
            negative = bool(result.sample.Time.lt(0).any())
            if negative:
                st.warning(
                    "Negative simulated times are retained. They cannot be sent to Life Data."
                )
            if failed < 3:
                st.caption(
                    "Life Data fitting requires at least three failures; this sample can still be saved as a draft."
                )
            st.download_button(
                "Download simulated CSV",
                result.sample.to_csv(index=False),
                "simulated-life-data.csv",
                "text/csv",
            )
            if st.button(
                "Send sample to Life Data",
                type="primary",
                disabled=negative or bool(state.get("save_error")),
            ):
                previous_doc = state.project_doc
                state.project_doc = transfer_to_life(
                    previous_doc, result, settings, current["last_run_id"]
                )
                if projects.persist():
                    projects.activate(state.project_path)
                    state.auto_initial_fit = False
                    st.rerun()
                state.project_doc = previous_doc
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr(
                "scenario.json",
                json.dumps(
                    {"settings": settings, "view": current["view"], "result": pack(result)},
                    indent=2,
                    allow_nan=False,
                ),
            )
            bundle.writestr("estimates.csv", result.comparison.to_csv(index=False))
            bundle.writestr("percentiles.csv", result.quantiles.to_csv(index=False))
            bundle.writestr("simulated-data.csv", result.sample.to_csv(index=False))
            bundle.writestr("chart.html", figure.to_html(include_plotlyjs=True))
            bundle.writestr("README.txt", "\n".join(NOTES))
        with explore_tab:
            st.download_button(
                "Download scenario ↓",
                archive.getvalue(),
                "distribution-scenario.zip",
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
