"""Accelerated life testing with one or two stresses."""

import io
import json
import zipfile
from copy import deepcopy

import numpy as np
import pandas as pd
import streamlit as st

import project_ui as projects
from adjusted_weibull import life_label
from alt import (
    ALT_MODELS,
    ALT_SETTINGS,
    ALT_VIEWS,
    DUAL_MODELS,
    DUAL_SETTINGS,
    DUAL_VIEWS,
    alt_example,
    dual_example,
    outside_test_region,
    prediction_table,
    stress_summary,
    use_condition,
    validate_alt_data,
)
from alt_plots import alt_chart
from analysis import distribution_values, fitted_survival_bounds
from estimates import confidence_label, parse_percentiles
from fit_jobs_ui import acknowledge, render_fit
from fitting import OPTIMIZERS
from life_data import map_import, observation_totals, with_counts
from mechanism_models import physical_parameters
from projects import change_stress_unit, fingerprint, frame_rows
from snapshots import pack
from stress_units import STRESS_TYPES, convert_stress, stress_label, unit_label
from workflow_ui import section


def replace_data(data, source, evidence_origin="Unspecified"):
    st.session_state.data = with_counts(data)
    projects.dataset().update(name=source, rows=frame_rows(st.session_state.data))
    projects.dataset()["engineering_evidence"] = {"origin": evidence_origin}
    st.session_state.p_dataset_name = source
    st.session_state.revision += 1
    st.session_state.pop("analysis_key", None)
    projects.sync_controls()
    projects.persist()


def stress_controls(second=False, dual=False):
    suffix = "2" if second else ""
    prefix = "Stress 2" if second else "Stress 1" if dual else "Stress"
    settings = projects.active()["settings"]
    old_type, old_unit = settings["stress_type" + suffix], settings["stress_unit" + suffix]
    if projects.dataset().get("metadata"):
        st.caption(
            prefix + ": " + stress_label(settings, second) + " · units managed in Dataset settings"
        )
        return
    kind = st.selectbox(
        prefix + " type",
        list(STRESS_TYPES),
        index=list(STRESS_TYPES).index(old_type),
        key="choose_stress_type" + suffix,
        help="Changing type clears this stress’s values for new input. Changing units within a type converts the data and use condition.",
    )
    if kind != old_type:
        target = STRESS_TYPES[kind][0]
    else:
        target = st.selectbox(
            prefix + " unit",
            STRESS_TYPES[kind],
            index=STRESS_TYPES[kind].index(old_unit),
            key="choose_stress_unit" + suffix,
            help="Converts this stress in the data and use condition. Run ALT analysis to update the fit.",
        )
    if kind != old_type or target != old_unit:
        if not projects.save_editor():
            st.error(st.session_state.save_error)
            st.stop()
        before = deepcopy(st.session_state.project_doc)
        try:
            changed_type = change_stress_unit(
                st.session_state.project_doc, projects.active(), kind, target, second
            )
        except ValueError as exc:
            st.error(str(exc))
            st.stop()
        if not projects.persist():
            st.session_state.project_doc = before
            st.error(st.session_state.save_error)
            st.stop()
        projects.activate(st.session_state.project_path)
        st.session_state.stress_notice = (
            f"{prefix}: enter {kind.lower()} values in Your data."
            if changed_type
            else f"{prefix}: data and use condition converted from {old_unit} to {target}. Run ALT analysis to update results."
        )
        st.rerun()
    if kind == "Custom":
        st.text_input(
            prefix + " custom unit",
            key="p_stress_custom_unit" + suffix,
            max_chars=30,
            help="Display label only; custom units have no automatic conversion.",
        )


def render():
    dual = projects.workspace() == "alt_dual"
    defaults = DUAL_SETTINGS if dual else ALT_SETTINGS
    views = DUAL_VIEWS if dual else ALT_VIEWS
    with st.sidebar:
        saved_indicator = projects.sidebar()
    st.title("Accelerated Life Testing")
    projects.analysis_details()
    if "stress_notice" in st.session_state:
        st.toast(st.session_state.pop("stress_notice"))
    analysis_tab, data_tab = st.tabs(["Analysis", "Your data"])
    with analysis_tab, section("Analysis setup"):
        mode_col, unit_col, confidence_col = st.columns(3)
        with mode_col:
            projects.alt_stress_selector()
        unit_col.selectbox(
            "Time unit",
            ["hours", "cycles", "days", "months", "years"],
            key="p_unit",
            disabled=bool(projects.dataset().get("metadata")),
            help="Labels the entered times; does not convert them.",
        )
        stress_cols = st.columns(2) if dual else [st.container()]
        with stress_cols[0]:
            stress_controls(dual=dual)
        if dual:
            with stress_cols[1]:
                stress_controls(second=True, dual=True)
        st.multiselect(
            "ALT models",
            DUAL_MODELS if dual else ALT_MODELS,
            key="p_models",
            help="Lifetime distribution / stress–life relationship. Power Exponential applies Exponential to stress 1 and Power to stress 2. Fits use maximum likelihood and a common shape or spread across stresses.",
        )
        confidence_col.number_input(
            "Confidence level (%)", min_value=0.01, max_value=99.99, step=0.5, key="p_confidence"
        )
        with st.expander("Advanced fitting options"):
            st.selectbox("Optimizer", list(OPTIMIZERS), key="p_optimizer")
            st.text_input(
                "Stress 1 name" if dual else "Stress name",
                key="p_stress_name",
                max_chars=60,
                disabled=bool(projects.dataset().get("metadata")),
            )
            if dual:
                st.text_input(
                    "Stress 2 name",
                    key="p_stress_name2",
                    max_chars=60,
                    disabled=bool(projects.dataset().get("metadata")),
                )
        run_clicked = st.button("Run ALT analysis →", type="primary", width="stretch")
    unit, stress_unit = st.session_state.p_unit, st.session_state.p_stress_unit
    stress_unit2 = st.session_state.p_stress_unit2 if dual else None
    labels = {key: st.session_state["p_" + key] for key in defaults}
    with data_tab:
        projects.data_source()
        with section("Import data"):
            csv_tab, paste_tab = st.tabs(["Upload CSV", "Paste table"])
            with csv_tab:
                upload = st.file_uploader("ALT CSV file", type=["csv"])
                if upload:
                    try:
                        incoming = pd.read_csv(upload, sep=None, engine="python")
                        columns = list(incoming.columns)
                        if not columns:
                            raise ValueError("Include a header and data rows.")

                        def guess(name):
                            return next(
                                (i for i, c in enumerate(columns) if str(c).lower() == name), 0
                            )

                        a, b = st.columns(2)
                        time_col = a.selectbox("Time column", columns, index=guess("time"))
                        stress_col = b.selectbox("Stress column", columns, index=guess("stress"))
                        if dual:
                            stress_col2 = b.selectbox(
                                "Stress 2 column", columns, index=guess("stress2")
                            )
                        status_options = ["All failures"] + columns
                        status_col = a.selectbox(
                            "Status column",
                            status_options,
                            index=guess("status") + 1
                            if any(str(c).lower() == "status" for c in columns)
                            else 0,
                            help="Failed / Censored, F / C, or 1 / 0. 1 = failed.",
                        )
                        count_options = ["One per row"] + columns
                        count_col = b.selectbox(
                            "Count column",
                            count_options,
                            index=guess("count") + 1
                            if any(str(c).lower() == "count" for c in columns)
                            else 0,
                        )
                        st.dataframe(incoming.head(), hide_index=True)
                        if st.button("Use this ALT CSV"):
                            chosen = (
                                [time_col, stress_col]
                                + ([] if status_col == status_options[0] else [status_col])
                                + ([] if count_col == count_options[0] else [count_col])
                            )
                            if dual:
                                chosen.append(stress_col2)
                            if len(set(chosen)) != len(chosen):
                                raise ValueError("Choose a different source column for each field.")
                            data = map_import(
                                incoming,
                                time_col,
                                None if status_col == status_options[0] else status_col,
                                None if count_col == count_options[0] else count_col,
                            )
                            data["Stress"] = incoming[stress_col]
                            if dual:
                                data["Stress2"] = incoming[stress_col2]
                            replace_data(
                                validate_alt_data(data, stress_unit, stress_unit2), upload.name
                            )
                            st.rerun()
                    except (ValueError, UnicodeError, pd.errors.ParserError) as exc:
                        st.error(str(exc))
            with paste_tab:
                pasted = st.text_area(
                    "ALT table",
                    placeholder="Time,Status,Stress,Stress2,Count\n120,Failed,90,85,1\n250,Censored,90,85,2"
                    if dual
                    else "Time,Status,Stress,Count\n120,Failed,90,1\n250,Censored,90,2",
                    help="Use Time, Status, Stress"
                    + (", Stress2" if dual else "")
                    + ", and optional Count headers.",
                )
                if st.button("Use pasted ALT data"):
                    try:
                        data = pd.read_csv(io.StringIO(pasted), sep=None, engine="python")
                        replace_data(
                            validate_alt_data(data, stress_unit, stress_unit2),
                            "Pasted ALT observations",
                        )
                        st.rerun()
                    except (ValueError, UnicodeError, pd.errors.ParserError) as exc:
                        st.error(str(exc))
        left, right = st.columns([3, 1])
        left.caption(projects.dataset()["name"])
        if right.button(
            "Load dual-stress example" if dual else "Load temperature example", width="stretch"
        ):
            # The example values are Celsius; don't silently relabel them.
            example = dual_example() if dual else alt_example()
            if st.session_state.p_stress_type != "Temperature":
                st.error("Select a temperature stress unit before loading this example.")
                example = None
            elif example is not None:
                example.Stress = convert_stress(example.Stress, "°C", stress_unit)
            if dual and st.session_state.p_stress_type2 != "Humidity":
                st.error("Select Humidity for stress 2 to load this example.")
                example = None
            elif dual and example is not None:
                example.Stress2 = convert_stress(example.Stress2, "%RH", stress_unit2)
            if example is not None:
                replace_data(
                    example,
                    "Example · temperature & humidity ALT" if dual else "Example · temperature ALT",
                    "Synthetic",
                )
                st.rerun()
        edited = st.data_editor(
            st.session_state.data,
            key=f"editor_{st.session_state.revision}",
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            height=380,
            column_config={
                "Time": st.column_config.NumberColumn(f"Time ({unit})", required=True),
                "Stress": st.column_config.NumberColumn(stress_label(labels), required=True),
                **(
                    {
                        "Stress2": st.column_config.NumberColumn(
                            stress_label(labels, True), required=True
                        )
                    }
                    if dual
                    else {}
                ),
                "Status": st.column_config.SelectboxColumn(
                    "Outcome", options=["Failed", "Censored"], required=True
                ),
                "Count": st.column_config.NumberColumn(
                    "Count", min_value=1, max_value=10000, step=1, default=1, required=True
                ),
            },
        )
        st.download_button(
            "Download ALT data CSV", edited.to_csv(index=False), "alt-data.csv", "text/csv"
        )
    projects.dataset()["rows"] = frame_rows(edited)
    projects.sync_controls()
    projects.persist()
    settings = {key: st.session_state["p_" + key] for key in defaults}
    validation_error = None
    data = edited
    try:
        data = validate_alt_data(edited, stress_unit, stress_unit2)
        if not settings["models"]:
            raise ValueError("Select at least one ALT model.")
    except (ValueError, OverflowError, FloatingPointError) as exc:
        validation_error = str(exc)
    key = fingerprint(frame_rows(data), settings)
    initial = st.session_state.pop("auto_initial_fit", False)
    with analysis_tab:
        fitting = render_fit(
            projects.workspace(),
            frame_rows(data),
            settings,
            key,
            bool((run_clicked or initial) and not validation_error),
        )
        st.caption(
            f"{projects.dataset()['name']} / {'Dual stress' if dual else 'Single stress'} / Time in {unit}"
        )
        try:
            if validation_error:
                raise ValueError(validation_error)
            if st.session_state.get("analysis_key") != key:
                if not fitting:
                    st.info("Data or settings have changed. Run ALT analysis to update results.")
            else:
                result = st.session_state.result
                total, failures, censored = observation_totals(data)
                conditions = (
                    len(data[["Stress", "Stress2"]].drop_duplicates())
                    if dual
                    else data.Stress.nunique()
                )
                st.markdown(
                    f"**{total:,} observations** · {failures:,} failures · {censored:,} censored · {conditions} stress "
                    + ("pairs" if dual else "levels")
                )
                if failures < 10:
                    st.warning("Fewer than 10 failures — ALT estimates may be imprecise.")
                if result.notices:
                    with st.expander("Fitting messages"):
                        for notice in result.notices:
                            st.warning(notice)
                names = result.comparison.Model.tolist()
                if st.session_state.p_selected not in names:
                    st.session_state.p_selected = names[0]
                cols = st.columns([1.4, 1, 1, 1] if dual else [1.4, 1, 1])
                a, b, c = cols[:3]
                selected = a.selectbox("Model to explore", names, key="p_selected")
                b.number_input(
                    f"Use stress 1 ({unit_label(settings)})"
                    if dual
                    else f"Use stress ({unit_label(settings)})",
                    key="p_use_stress",
                    format="%.6g",
                    help=stress_label(settings),
                )
                if dual:
                    c.number_input(
                        f"Use stress 2 ({unit_label(settings, True)})",
                        key="p_use_stress2",
                        format="%.6g",
                        help=stress_label(settings, True),
                    )
                cols[-1].number_input(
                    f"Target time ({unit})", min_value=0.0, max_value=1e12, key="p_mission"
                )
                handoff_slot = st.container()
                with section("Life estimates"):
                    st.text_input(
                        "Failure percentiles (%)",
                        key="p_life_percentiles",
                        help="For example 1, 5, 10, 50, 90. B10 means 10% failed.",
                    )
                # Persist even unfinished prediction edits; previous runs stay immutable.
                projects.sync_controls()
                projects.persist()
                view = projects.active()["view"]
                use = use_condition(result, view)
                quantiles = parse_percentiles(view["life_percentiles"])
                model = result.fits[selected]
                physical_name, physical_table = physical_parameters(
                    model, result.stress_unit, result.stress_unit2
                )
                if physical_name:
                    st.caption("Equivalent physical form: " + physical_name)
                dist = model.distribution(use, result.confidence)
                survival = float(distribution_values(dist, view["mission"]))
                metrics = st.columns(4)
                metrics[0].metric("Survival at target", f"{survival:.1%}")
                metrics[1].metric(f"B10 · {unit}", life_label(float(dist.quantile(0.1))))
                metrics[2].metric(f"Median · {unit}", life_label(float(dist.quantile(0.5))))
                metrics[3].metric(f"Mean life · {unit}", life_label(float(dist.mean)))
                if outside_test_region(data, view):
                    st.caption(
                        "Use condition is outside the tested stress "
                        + ("pair region" if dual else "range")
                        + " — extrapolated prediction."
                    )
                if model.family == "Normal" and float(dist.CDF(xvals=0, show_plot=False)) > 0.00005:
                    st.caption(
                        f"Normal model assigns {float(dist.CDF(xvals=0, show_plot=False)):.2%} probability to negative life at this use condition."
                    )
                chart_tab, estimates_tab, diagnostics_tab = st.tabs(
                    ["Chart", "Estimates & models", "Diagnostics"]
                )
                with chart_tab:
                    st.selectbox("Plot view", views, key="p_plot_view")
                    a, b, c, d = st.columns(4)
                    a.toggle("Data points", key="p_show_points")
                    b.toggle(
                        "Fitted curve CI",
                        key="p_show_fitted_ci",
                        disabled=model.covariance is None,
                        help="Approximate pointwise bounds from the full ALT parameter covariance. Heatmap bounds appear on hover; survival and probability views show use-condition bands.",
                    )
                    life_view = st.session_state.p_plot_view in {"Life vs stress", "Life heatmap"}
                    c.toggle("Kaplan–Meier", key="p_show_km", disabled=life_view)
                    d.toggle("Kaplan–Meier CI", key="p_show_km_ci", disabled=life_view)
                    projects.sync_controls()
                    view = projects.active()["view"]
                    chart = alt_chart(result, selected, data, settings, view)
                    st.plotly_chart(chart, width="stretch", config={"displaylogo": False})
                with estimates_tab:
                    st.subheader("Model comparison")
                    st.dataframe(
                        result.comparison.style.format(precision=2, na_rep="Not available"),
                        hide_index=True,
                        width="stretch",
                    )
                    st.caption(f"Lowest BIC: {names[0]}")
                    life = prediction_table(model, use, result.confidence, quantiles)
                    stresses = stress_summary(
                        model, data, stress_unit, use, result.confidence, stress_unit2
                    )
                    if dual and view["plot_view"] == "Life heatmap":
                        st.caption(
                            "Color shows median life. Hover for estimates and confidence bounds; markers show tested conditions and your use condition."
                        )
                    with section("Use-condition estimates & parameters"):
                        st.caption(
                            f"MLE · {model.optimizer} · {confidence_label(result.confidence)} approximate confidence intervals"
                        )
                        if model.covariance is None:
                            st.caption("Confidence intervals unavailable for this fit.")
                        elif view["mission"] > 0:
                            lo, hi = fitted_survival_bounds(
                                dist,
                                np.array([view["mission"], view["mission"]]),
                                result.confidence,
                            )
                            if np.isfinite([lo[0], hi[0]]).all():
                                st.caption(
                                    f"Survival at target: {survival:.1%} ({lo[0]:.1%}–{hi[0]:.1%})"
                                )
                        st.dataframe(
                            life,
                            hide_index=True,
                            width="stretch",
                            column_config={
                                "Quantile": st.column_config.NumberColumn(
                                    "Failure percentile", format="percent"
                                )
                            },
                        )
                        st.dataframe(model.results, hide_index=True, width="stretch")
                        if physical_name:
                            st.dataframe(physical_table, hide_index=True, width="stretch")
                            if (physical_table["Point Estimate"] < 0).any():
                                st.caption(
                                    "A fitted physical coefficient is negative; verify the mechanism and stress trend before extrapolating."
                                )
                        st.dataframe(
                            stresses,
                            hide_index=True,
                            width="stretch",
                            column_config={
                                "Stress": stress_label(settings),
                                **({"Stress2": stress_label(settings, True)} if dual else {}),
                            },
                        )
                        st.caption(
                            "Acceleration factor = characteristic life at use stress / at test stress. Temperature-model coefficients use Kelvin."
                        )
                with diagnostics_tab:
                    st.dataframe(
                        model.diagnostics,
                        hide_index=True,
                        width="stretch",
                        column_config={
                            "stress": stress_label(settings),
                            **({"stress 2": stress_label(settings, True)} if dual else {}),
                        },
                    )
                    st.caption(
                        "Per-stress fits compared with the common shape or spread assumption; parameter intervals do not include model-choice uncertainty."
                    )
                meta = {
                    **projects.result_record(result),
                    "workspace": "alt",
                    "settings": settings,
                    "view": view,
                    "result": pack(result),
                }
                bundle = io.BytesIO()
                with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("analysis.json", json.dumps(meta, indent=2, allow_nan=False))
                    for name, table in [
                        ("data", data),
                        ("model-comparison", result.comparison),
                        ("parameters", model.results),
                        ("life-estimates", life),
                        ("stress-summary", stresses),
                    ]:
                        archive.writestr(name + ".csv", table.to_csv(index=False))
                    if physical_name:
                        archive.writestr(
                            "physical-parameters.csv", physical_table.to_csv(index=False)
                        )
                    archive.writestr("alt-plot.html", chart.to_html(include_plotlyjs=True))
                    archive.writestr(
                        "README.txt",
                        "ALT analysis. Failed = observed failure; Censored = still operating. Count repeats an exact time/stress/outcome. Dual-stress data include Stress and Stress2. Temperature inputs and use conditions are converted to Kelvin; other stresses retain entered units. Power Exponential applies Exponential to stress 1 and Power to stress 2. Life-estimate Quantile is failed fraction. Bounds are approximate pointwise delta-method intervals using the full parameter covariance; heatmap confidence bounds appear on hover. Extrapolation assumes the stress–life relationship and common shape/spread continue to the use condition. Acceleration factors are characteristic-life ratios, not guaranteed lifetime multipliers. Constant stress per unit only; no step-stress histories.\n",
                    )
                st.download_button(
                    "Download ALT analysis bundle ↓",
                    bundle.getvalue(),
                    "alt-analysis.zip",
                    "application/zip",
                    type="primary",
                )
                current = projects.active()
                last = (
                    projects.store().get_run(current["last_run_id"])
                    if current["last_run_id"]
                    else None
                )
                if (
                    run_clicked
                    or last is None
                    or last["fingerprint"] != key
                    or last["settings"] != settings
                    or last["view"] != view
                    or last["notes"] != current["notes"]
                    or last["analysis_name"] != current["name"]
                    or last["dataset_name"] != projects.dataset()["name"]
                ):
                    snapshot = projects.capture_run(result, data, settings, view)
                    previous = current["last_run_id"]
                    current["last_run_id"] = snapshot["id"]
                    if not projects.persist(run=snapshot):
                        current["last_run_id"] = previous
                if current["last_run_id"] and not st.session_state.get("save_error"):
                    acknowledge(result)
                    from model_library import reference
                    from model_library_ui import use_model

                    saved_run = projects.store().get_run(current["last_run_id"])
                    if saved_run["fingerprint"] == key:
                        with handoff_slot:
                            use_model(
                                reference(saved_run, selected, st.session_state.project_doc["id"]),
                                "alt_plan_handoff",
                            )
        except (ValueError, OverflowError, FloatingPointError) as exc:
            st.error(str(exc))
            if run_clicked:
                st.session_state.pop("analysis_key", None)
    projects.report_shortcut()
    if st.session_state.get("save_error"):
        saved_indicator.error("Not saved")
        st.error(st.session_state.save_error)
        st.download_button(
            "Download unsaved draft",
            json.dumps(st.session_state.project_doc, indent=2),
            "unsaved-project.json",
            "application/json",
        )
        if st.button("Reload saved project"):
            projects.activate(st.session_state.project_path)
            st.rerun()
    else:
        saved_indicator.caption(
            "✓ Saved · " + st.session_state.saved_at[11:19] + " UTC",
            help="Edits save when committed; completed results and chart choices are saved automatically.",
        )
