"""Run with: streamlit run app.py"""

import io
import json
import zipfile
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import streamlit as st

import project_ui as projects
from adjusted_weibull import life_label, life_status
from analysis import (
    MODELS,
    distribution_values,
    sample_data,
    survival_chart,
    validate_data,
)
from diagnostics import DIAGNOSTIC_VIEWS
from estimates import CI_ORIENTATIONS, parse_percentiles
from fit_jobs_ui import acknowledge, render_fit
from fitting import FIT_DEFAULTS, METHODS, OPTIMIZERS, fit_description
from life_data import grouped_example, map_import, observation_totals, with_counts
from life_plots import CI_VIEWS, PLOT_VIEWS
from models import MODEL_SPECS, model_notes
from projects import fingerprint as input_fingerprint
from projects import frame_rows
from server_ui import require_session
from workflow_ui import section

st.set_page_config(page_title="Reliability Workstation", page_icon="◈", layout="wide")
require_session()
st.markdown(
    """<style>
 .block-container {max-width:1320px; padding-top:2.3rem; padding-bottom:3rem;}
 h1 {font-weight:650!important; letter-spacing:-1.5px!important;}
 h2,h3 {letter-spacing:-.5px!important;}
 [data-testid="stMetric"] {background:white;border:1px solid #e1e9e4;border-radius:12px;padding:18px 20px;}
 [data-testid="stMetricLabel"] {color:#647a70;}
 [data-testid="stMetricValue"] {font-size:1.8rem;}
 [data-testid="stSidebar"] {border-right:1px solid #dce7df;}
 .subtle {color:#71827b;font-size:13px;}
 .brand {font-size:22px;font-weight:700;letter-spacing:-.7px;margin:8px 0 3px;}
 .brand span {color:#087f72;}
 button[data-baseweb="tab"] {font-size:15px;padding-left:16px;padding-right:16px;}
 </style>""",
    unsafe_allow_html=True,
)

projects.initialize()
st.sidebar.markdown("### ◈ Reliability")
from organization_ui import assignments, library, navigation

navigation()
page = st.session_state.get("organization_page")
if page in {"part", "system"}:
    library(page)
    st.stop()
if page == "assignment":
    assignments()
    st.stop()
if st.session_state.get("project_overview"):
    from model_library_ui import render_overview

    render_overview()
    st.stop()
if st.session_state.get("creating_analysis") or st.session_state.get("dataset_editor"):
    with st.sidebar:
        if st.button("Return to analysis") and projects.save_editor():
            st.session_state.creating_analysis = False
            st.session_state.dataset_editor = False
            projects.activate(st.session_state.project_path)
            st.rerun()
    if st.session_state.get("creating_analysis"):
        projects.analysis_creation()
    else:
        st.title("Dataset settings")
        st.caption(projects.active()["name"])
        from data_manager_ui import render_datasets

        render_datasets()
    if st.session_state.get("save_error"):
        st.error(st.session_state.save_error)
        import json

        st.download_button(
            "Download unsaved draft",
            json.dumps(st.session_state.project_doc, indent=2),
            "unsaved-project.json",
            "application/json",
        )
        if st.button("Reload saved project"):
            projects.activate(st.session_state.project_path)
            st.rerun()
    st.stop()
if projects.active() is None:
    from model_library_ui import render_overview

    render_overview()
    st.stop()
from model_library_ui import return_to_destination

return_to_destination()
projects.workspace_switcher()
if projects.workspace() == "system":
    from system_ui import render

    render()
    st.stop()
if projects.workspace() == "mission":
    from mission_workspace_ui import render

    render()
    st.stop()
if projects.workspace() in {"physics", "physics_strain", "physics_crack", "physics_mechanism"}:
    projects.physics_method_selector()
if projects.workspace() == "physics_mechanism":
    from mechanism_models_ui import render

    render()
    st.stop()
if projects.workspace() == "physics_crack":
    from crack_growth_ui import render

    render()
    st.stop()
if projects.workspace() == "physics_strain":
    from strain_life_ui import render

    render()
    st.stop()
if projects.workspace() == "physics":
    from fatigue_ui import render

    render()
    st.stop()

if projects.workspace() == "stress_strength":
    from stress_strength_ui import render

    render()
    st.stop()
if projects.workspace() == "explorer":
    from explorer_ui import render

    render()
    st.stop()
if projects.workspace() in {"repairable", "maintenance"}:
    projects.repairable_method_selector()
if projects.workspace() == "maintenance":
    from maintenance_ui import render

    render()
    st.stop()
if projects.workspace() == "repairable":
    from repairable_ui import render

    render()
    st.stop()
if projects.workspace() == "planning":
    from planning_ui import render

    render()
    st.stop()
if projects.workspace() in {"alt", "alt_dual"}:
    from alt_ui import render

    render()
    st.stop()


def replace_data(data, source, evidence_origin="Unspecified"):
    data = with_counts(data)
    st.session_state.data = data
    st.session_state.source = source
    projects.dataset()["name"] = source
    projects.dataset()["rows"] = frame_rows(data)
    projects.dataset()["engineering_evidence"] = {"origin": evidence_origin}
    st.session_state.p_dataset_name = source
    st.session_state.revision += 1
    st.session_state.pop("analysis_key", None)
    projects.sync_controls()
    projects.persist()


with st.sidebar:
    saved_indicator = projects.sidebar()
st.title("Life Data")
projects.analysis_details()
analysis_tab, data_tab = st.tabs(["Analysis", "Your data"])
with analysis_tab, section("Analysis setup"):
    unit_col, confidence_col, percentile_col = st.columns(3)
    unit = unit_col.selectbox(
        "Time unit",
        ["hours", "cycles", "days", "months", "years", "fraction"],
        key="p_unit",
        disabled=bool(projects.dataset().get("metadata")),
        help="Labels your data; changing this does not convert the values.",
    )
    models = st.multiselect(
        "Distributions to fit",
        list(MODELS),
        key="p_models",
        help="Unmarked models have two parameters, except Exponential (one). 3P and Exponential 2P add a fitted threshold. Beta requires all observations strictly between 0 and 1. Mixture, competing risks, DS, ZI and DSZI require MLE. DS estimates an eventual failure fraction; ZI models failures at time zero; DSZI combines both.",
    )
    if "p_confidence_preset" not in st.session_state:
        st.session_state.p_confidence_preset = (
            st.session_state.p_confidence
            if st.session_state.p_confidence in [90, 95, 99]
            else "Custom"
        )
    preset = confidence_col.selectbox(
        "Confidence level", [90, 95, 99, "Custom"], key="p_confidence_preset"
    )
    if preset == "Custom":
        if "p_custom_confidence" not in st.session_state:
            st.session_state.p_custom_confidence = float(st.session_state.p_confidence)
        confidence = confidence_col.number_input(
            "Custom confidence (%)",
            min_value=0.01,
            max_value=99.99,
            step=0.1,
            format="%.2f",
            key="p_custom_confidence",
        )
    else:
        confidence = preset
    st.session_state.p_confidence = confidence
    with percentile_col:
        st.text_input(
            "Failure percentiles (%)",
            key="p_life_percentiles",
            help="Up to 20 values, e.g. 1, 5, 10, 50, 90. B1 means 1% failed (99% surviving). The B10 and median summary cards stay fixed.",
        )
    with st.expander("Advanced fitting options"):
        method = st.selectbox(
            "Fitting method",
            list(METHODS),
            format_func=lambda v: METHODS[v],
            key="p_method",
            help="Rank regression uses censor-adjusted positions. Some distributions use nonlinear least squares; the actual method is recorded in results.",
        )
        st.selectbox(
            "Optimizer",
            list(OPTIMIZERS),
            key="p_optimizer",
            disabled=method != "MLE",
            help="Automatic accepts the first successful optimizer. Try all keeps the best successful likelihood.",
        )
        st.number_input(
            "Fixed Weibull shape β",
            min_value=0.000001,
            value=None,
            key="p_force_beta",
            help="Weibull 2P only. Leave blank to estimate.",
        )
        st.number_input(
            "Fixed Normal σ",
            min_value=0.000001,
            value=None,
            key="p_normal_sigma",
            help="Normal 2P only, in the selected time unit. Leave blank to estimate.",
        )
        st.number_input(
            "Fixed Lognormal σ",
            min_value=0.000001,
            value=None,
            key="p_lognormal_sigma",
            help="Lognormal 2P only, on the natural-log scale. Leave blank to estimate.",
        )
    run = st.button("Run analysis →", type="primary", width="stretch")

with data_tab:
    projects.data_source()
    with section("Import data"):
        upload_tab, paste_tab = st.tabs(["Upload CSV", "Paste failure times"])
        with upload_tab:
            uploaded = st.file_uploader("CSV file", type=["csv"])
            if uploaded:
                try:
                    incoming = pd.read_csv(uploaded, sep=None, engine="python")
                    if incoming.empty or len(incoming.columns) == 0:
                        raise ValueError("The CSV is empty. Include a header and data rows.")
                    cols = list(incoming.columns)
                    left, right = st.columns(2)
                    time_guess = next(
                        (i for i, c in enumerate(cols) if str(c).lower() == "time"), 0
                    )
                    time_col = left.selectbox("Time column", cols, index=time_guess)
                    status_options = ["All observations are failures"] + cols
                    status_guess = next(
                        (
                            i + 1
                            for i, c in enumerate(cols)
                            if str(c).lower() in ["status", "event", "failed", "category"]
                        ),
                        0,
                    )
                    status_col = right.selectbox(
                        "Status column",
                        status_options,
                        index=status_guess,
                        help="Failed / Censored, F / C, or 1 / 0. 1 = failed; 0 = censored.",
                    )
                    count_options = ["One per row"] + cols
                    count_guess = next(
                        (
                            i + 1
                            for i, c in enumerate(cols)
                            if str(c).lower() in ["count", "quantity", "qty", "frequency", "n"]
                        ),
                        0,
                    )
                    count_col = st.selectbox(
                        "Count column",
                        count_options,
                        index=count_guess,
                        help="Number of units with this exact time and outcome, not a time interval.",
                    )
                    st.dataframe(incoming.head(5), hide_index=True, width="stretch")
                    if st.button("Use this CSV", type="primary"):
                        mapped = map_import(
                            incoming,
                            time_col,
                            None if status_col == status_options[0] else status_col,
                            None if count_col == count_options[0] else count_col,
                        )
                        replace_data(validate_data(mapped), uploaded.name)
                        st.rerun()
                except (ValueError, UnicodeError, pd.errors.ParserError) as exc:
                    st.error(str(exc))
        with paste_tab:
            pasted = st.text_area(
                "Failure times",
                placeholder="230, 410, 560, 625, 710",
                help="Separate numbers with spaces, commas, semicolons, or new lines. No header; use a period for decimals.",
            )
            censored_text = st.text_area("Censored times (optional)", placeholder="900, 1200, 1500")
            if st.button("Use pasted data"):
                import re

                try:
                    f = [float(v) for v in re.split(r"[,;\s]+", pasted.strip()) if v]
                    c = [float(v) for v in re.split(r"[,;\s]+", censored_text.strip()) if v]
                    replace_data(
                        validate_data(
                            pd.DataFrame(
                                {
                                    "Time": f + c,
                                    "Status": ["Failed"] * len(f) + ["Censored"] * len(c),
                                }
                            )
                        ),
                        "Pasted observations",
                    )
                    st.rerun()
                except ValueError as exc:
                    st.error(f"Could not import these values. {exc}")
    a, b, c = st.columns([3, 1, 1.3])
    a.caption(st.session_state.source)
    if b.button("Load example", width="stretch"):
        replace_data(sample_data(), "Example · component life test", "Synthetic")
        st.rerun()
    if c.button("Load grouped example", width="stretch"):
        replace_data(grouped_example(), "Example · grouped life test", "Synthetic")
        st.rerun()
    edited = st.data_editor(
        st.session_state.data,
        key=f"editor_{st.session_state.revision}",
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        height=380,
        column_config={
            "Time": st.column_config.NumberColumn(f"Time ({unit})", required=True, format="%.3f"),
            "Status": st.column_config.SelectboxColumn(
                "Outcome",
                options=["Failed", "Censored"],
                required=True,
                help="Censored: still working when observation ended.",
            ),
            "Count": st.column_config.NumberColumn(
                "Count",
                required=True,
                default=1,
                min_value=1,
                max_value=10000,
                step=1,
                format="%d",
                help="Number of units at this exact time and outcome. Use 1 for individual observations.",
            ),
        },
    )
    st.download_button("Download data CSV", edited.to_csv(index=False), "life-data.csv", "text/csv")
    st.download_button(
        "Download example CSV",
        sample_data().to_csv(index=False),
        "example-life-data.csv",
        "text/csv",
    )
    st.download_button(
        "Download grouped example CSV",
        grouped_example().to_csv(index=False),
        "example-grouped-life-data.csv",
        "text/csv",
    )


projects.dataset()["rows"] = frame_rows(edited)
projects.sync_controls()
projects.persist()
fit_options = {key: st.session_state["p_" + key] for key in FIT_DEFAULTS}
settings = {
    "unit": unit,
    "models": models,
    "confidence": confidence,
    "life_percentiles": st.session_state.p_life_percentiles,
    **fit_options,
}

valid_data, validation_error = None, None
try:
    valid_data = validate_data(edited)
    quantiles = parse_percentiles(st.session_state.p_life_percentiles)
except ValueError as exc:
    validation_error = str(exc)

with analysis_tab:
    st.caption(f"{st.session_state.source}  /  Time in {unit}")
    initial = st.session_state.pop("auto_initial_fit", False)
    fit_rows = frame_rows(valid_data if valid_data is not None else edited)
    fitting = render_fit(
        "life",
        fit_rows,
        settings,
        input_fingerprint(fit_rows, settings),
        bool((run or initial) and not validation_error and models),
    )
    if validation_error:
        st.error(validation_error)
    elif not models:
        st.info("Select at least one distribution in Analysis setup.")
    elif valid_data is not None:
        data = valid_data
        fingerprint = input_fingerprint(frame_rows(data), settings)
        if st.session_state.get("analysis_key") != fingerprint:
            if not fitting:
                st.info("Data or settings have changed. Run analysis to update results.")
        else:
            result = st.session_state.result
            total, n_failures, n_censored = observation_totals(data)
            st.markdown(
                f"**{total:,} observations** &nbsp; · &nbsp; {n_failures:,} failures &nbsp; · &nbsp; {n_censored:,} censored &nbsp; · &nbsp; {confidence}% confidence"
            )
            if n_failures < 10:
                st.warning("Fewer than 10 failures — estimates may be imprecise.")
            if result.notices:
                with st.expander("Fitting messages", expanded=True):
                    for notice in result.notices:
                        st.warning(notice)
            left, right = st.columns([1.2, 1])
            with left:
                names = list(result.fits)
                if st.session_state.get("p_selected") not in names:
                    st.session_state.p_selected = names[0]
                selected = st.selectbox("Model to explore", names, key="p_selected")
            with right:
                mission = st.number_input(
                    f"Estimate survival at ({unit})",
                    min_value=0.0,
                    max_value=1e12,
                    step=0.05 if data.Time.max() <= 1 else 100.0,
                    format="%.6f" if data.Time.max() <= 1 else "%.2f",
                    key="p_mission",
                )
            handoff_slot = st.container()
            fit = result.fits[selected]
            dist = fit.distribution
            survival = float(distribution_values(dist, mission))
            b10 = float(dist.quantile(0.1))
            median = float(dist.quantile(0.5))
            m1, m2, m3 = st.columns(3)
            m1.metric(
                f"Survive to {mission:,.6g} {unit}",
                f"{survival:.1%}",
                help="Point estimate from the selected distribution, not a guaranteed survival rate.",
            )
            m2.metric(
                f"B10 life · {unit}",
                life_label(b10),
                help="Time by which an estimated 10% of the population has failed (90% survives). Not reached: no finite time under the fitted model.",
            )
            m3.metric(
                f"Median life · {unit}",
                life_label(median),
                help="Time by which an estimated 50% of the population has failed. Not reached: no finite time under the fitted model.",
            )
            from allocation_requirement_ui import show_assessment

            show_assessment(result, settings, {"selected": selected})
            selected_notes = model_notes(selected, dist)
            if selected_notes:
                st.caption(" ".join(selected_notes))
            if mission > float(data.Time.max()):
                st.warning("Target time exceeds observed data — extrapolated estimate.")
            chart_tab, estimates_tab, tests_tab = st.tabs(
                ["Chart", "Estimates & models", "Goodness of fit"]
            )
            with chart_tab:
                plot_view = st.selectbox("Plot view", PLOT_VIEWS, key="p_plot_view")
                diagnostic = plot_view in DIAGNOSTIC_VIEWS
                references = ["Observed data"] + names
                if st.session_state.p_diagnostic_reference not in references:
                    st.session_state.p_diagnostic_reference = "Observed data"
                if diagnostic:
                    st.selectbox("Reference", references, key="p_diagnostic_reference")
                from life_diagnostics import NOTES as DIAGNOSTIC_NOTES
                from life_diagnostics import VIEWS as ADVANCED_VIEWS
                from life_diagnostics import histogram_table

                if plot_view == "Censor-aware histogram":
                    st.number_input(
                        "Histogram bins", min_value=3, max_value=60, step=1, key="p_histogram_bins"
                    )
                if plot_view == "Likelihood contours":
                    st.slider(
                        "Parameter range",
                        min_value=0.25,
                        max_value=3.0,
                        step=0.25,
                        key="p_contour_span",
                    )
                supports_ci = plot_view in CI_VIEWS
                supports_fitted_ci = (
                    supports_ci or plot_view == "Distribution probability"
                ) and MODEL_SPECS[selected].curve_ci
                a, b, c = st.columns(3)
                show_points = a.toggle(
                    "Data points",
                    key="p_show_points",
                    disabled=diagnostic
                    or plot_view in {"Censor-aware histogram", "Likelihood contours"},
                    help="Failures at censor-adjusted ranks. Density and hazard show observation times as bottom ticks.",
                )
                show_fitted_ci = b.toggle(
                    "Fitted curve CI",
                    key="p_show_fitted_ci",
                    disabled=not supports_fitted_ci,
                    help=f"{confidence}% pointwise model bounds; fitted thresholds held fixed. Unavailable for Beta, mixture, competing risks, DS/ZI/DSZI, density, hazard, and Q–Q/P–P.",
                )
                show_all = c.toggle(
                    "Compare fitted curves",
                    key="p_show_all",
                    disabled=plot_view == "Likelihood contours",
                )
                show_km = a.toggle("Kaplan–Meier", key="p_show_km", disabled=not supports_ci)
                show_km_ci = b.toggle(
                    "Kaplan–Meier CI", key="p_show_km_ci", disabled=not supports_ci
                )
                if MODEL_SPECS[selected].compound:
                    c.toggle(
                        "Show components",
                        key="p_show_components",
                        disabled=diagnostic or plot_view in ADVANCED_VIEWS,
                        help="Unweighted subpopulation distributions for mixtures; latent mechanism lifetimes for competing risks. Component labels are arbitrary.",
                    )
                if (
                    supports_fitted_ci
                    and show_fitted_ci
                    and plot_view != "Distribution probability"
                ):
                    st.selectbox(
                        "Confidence bounds on",
                        CI_ORIENTATIONS,
                        key="p_ci_orientation",
                        help="Reliability: uncertainty in survival at a fixed time. Time: uncertainty in life at a fixed failure percentile. Pointwise, two-sided intervals. Kaplan–Meier bands remain on reliability.",
                    )
                fig = survival_chart(
                    result,
                    selected,
                    data,
                    mission,
                    unit,
                    show_all=show_all,
                    ci_orientation=st.session_state.p_ci_orientation,
                    show_components=st.session_state.p_show_components,
                    diagnostic_reference=st.session_state.p_diagnostic_reference,
                    histogram_bins=st.session_state.p_histogram_bins,
                    contour_span=st.session_state.p_contour_span,
                    plot_view=plot_view,
                    show_points=show_points,
                    show_fitted_ci=show_fitted_ci,
                    show_km=show_km,
                    show_km_ci=show_km_ci,
                )
                st.plotly_chart(fig, width="stretch", config={"displaylogo": False})
                if plot_view in ADVANCED_VIEWS:
                    with st.expander("Diagnostic assumptions"):
                        for note in DIAGNOSTIC_NOTES:
                            st.write(note)
            from fit_quality_ui import render_metric_guide
            from life_diagnostics_ui import render_tests

            with tests_tab:
                gof = render_tests(selected, data, settings, fingerprint)
            with estimates_tab:
                st.subheader("Model comparison")
                st.dataframe(
                    result.comparison.style.format(precision=2, na_rep="Not available"),
                    hide_index=True,
                    width="stretch",
                )
                best = result.comparison.iloc[0]["Model"]
                st.caption(f"Lowest BIC: {best}")
                if method != "MLE":
                    st.caption(
                        "Scores evaluate least-squares estimates. Intervals use the library’s likelihood-curvature approximation."
                    )
                render_metric_guide()
                with section("Parameters & life estimates"):
                    st.caption(fit_description(fit))
                    st.markdown(f"**Fitted parameters · {confidence}% confidence intervals**")
                    st.dataframe(fit.results, hide_index=True, width="stretch")
                    st.markdown(f"**Life estimates ({unit})**")
                    st.dataframe(
                        fit.quantiles,
                        hide_index=True,
                        width="stretch",
                        column_config={
                            "Quantile": st.column_config.NumberColumn(
                                "Failure percentile", format="percent"
                            ),
                            "Lower Estimate": st.column_config.NumberColumn("Lower time bound"),
                            "Upper Estimate": st.column_config.NumberColumn("Upper time bound"),
                        },
                    )
            metadata = {
                **projects.result_record(result),
                "created_utc": datetime.now(UTC).isoformat(),
                "source": st.session_state.source,
                "unit": unit,
                "confidence": confidence / 100,
                "selected_model": selected,
                "candidate_models": models,
                "method": fit.method,
                "optimizer": fit.optimizer,
                "fitting_options": fit_options,
                "reliability_package": "0.9.0",
                "life_quantiles": quantiles,
                "goodness_of_fit": gof,
                "data_method": getattr(fit, "data_method", "Individual observations"),
                "input_rows": len(data),
                "observations": total,
                "failures": n_failures,
                "censored": n_censored,
                "mission_time": mission,
                "survival_probability": survival,
                "B10": b10 if np.isfinite(b10) else None,
                "B10_status": life_status(b10),
                "median": median if np.isfinite(median) else None,
                "median_status": life_status(median),
                "chart": {
                    "histogram_bins": st.session_state.p_histogram_bins,
                    "contour_span": st.session_state.p_contour_span,
                    "plot_view": plot_view,
                    "diagnostic_reference": st.session_state.p_diagnostic_reference,
                    "ci_orientation": "Reliability"
                    if plot_view == "Distribution probability"
                    else st.session_state.p_ci_orientation,
                    "show_components": st.session_state.p_show_components
                    and bool(MODEL_SPECS[selected].compound)
                    and not diagnostic,
                    "data_points": show_points
                    if not diagnostic
                    else st.session_state.p_diagnostic_reference == "Observed data",
                    "fitted_ci": show_fitted_ci and supports_fitted_ci,
                    "kaplan_meier": show_km and supports_ci,
                    "kaplan_meier_ci": show_km_ci and supports_ci,
                    "compare_models": show_all,
                },
                "notices": result.notices + selected_notes,
            }
            bundle = io.BytesIO()
            with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("analysis.json", json.dumps(metadata, indent=2, allow_nan=False))
                archive.writestr("data.csv", data.to_csv(index=False))
                archive.writestr("model-comparison.csv", result.comparison.to_csv(index=False))
                if gof:
                    archive.writestr(
                        "goodness-of-fit.json", json.dumps(gof, indent=2, allow_nan=False)
                    )
                    archive.writestr(
                        "goodness-of-fit.csv", pd.DataFrame(gof["tests"]).to_csv(index=False)
                    )
                if plot_view == "Censor-aware histogram":
                    archive.writestr(
                        "histogram.csv",
                        histogram_table(data, st.session_state.p_histogram_bins)[0].to_csv(
                            index=False
                        ),
                    )
                if plot_view in ADVANCED_VIEWS:
                    archive.writestr("diagnostic-notes.txt", "\n".join(DIAGNOSTIC_NOTES))
                archive.writestr("parameters.csv", fit.results.to_csv(index=False))
                archive.writestr("life-estimates.csv", fit.quantiles.to_csv(index=False))
                archive.writestr("life-data-plot.html", fig.to_html(include_plotlyjs=True))
                archive.writestr(
                    "README.txt",
                    "Reliability Workstation analysis\n\nCount is the number of units at the exact time and outcome in each row, not a time-interval count. Count defaults to 1 for individual observations. All counts contribute to fitting and empirical plots. Failed is an observed failure; Censored is a unit still operating at the end of observation. Zero-time failures require Weibull ZI or DSZI; incompatible models are excluded without dropping rows. Not reached means a life quantile has no finite time under the fitted model (null in JSON, with an explicit status). Zero-time failure probability is separate from positive-time density and hazard. Log-time plots omit zero-time observations and say how many. Requested fitting options and actual method/optimizer are in analysis.json. Fixed-parameter intervals are conditional on the chosen values. Least-squares scores and likelihood-curvature intervals are evaluated at the least-squares estimates. Times and chart settings are in analysis.json.\n\nFailure points use censor-adjusted plotting positions. Bottom ticks mark observation times: censored times on all views, and failure times too on density and hazard. Fitted confidence bands are two-sided pointwise model bounds, with time or reliability orientation recorded in analysis.json. Life-table quantiles are failed fractions (0.01 = B1); their intervals are on time at the selected confidence level. The B10 and median summary values stay fixed regardless of the requested table percentiles. Density, hazard, Q-Q and P-P have no fitted confidence bands or Kaplan-Meier overlays. Q-Q and P-P compare censor-adjusted failure ranks or two fitted models (quantiles 0.001 to 0.999); the diagonal indicates agreement, not a statistical test. Weibull probability uses logarithmic time and a Weibull probability scale. Numerically unavailable tails and infinite transformed endpoints are omitted. Kaplan-Meier and its confidence band are separate optional overlays. Each band is labeled in the legend.\n\nB10 means 10% failed / 90% surviving. Metrics are model point estimates. Parameter and quantile confidence intervals assume the selected distribution. BIC ranks only the fitted candidates.\n",
                )
            st.download_button(
                "Download analysis bundle ↓",
                bundle.getvalue(),
                "reliability-analysis.zip",
                "application/zip",
                type="primary",
            )
            projects.sync_controls()
            current = projects.active()
            last = (
                projects.store().get_run(current["last_run_id"]) if current["last_run_id"] else None
            )
            from allocation_workflow import requirement_changed

            if (
                last is None
                or requirement_changed(last, current)
                or last["fingerprint"] != fingerprint
                or last["view"] != current["view"]
                or last["notes"] != current["notes"]
                or last["analysis_name"] != current["name"]
                or last["dataset_name"] != projects.dataset()["name"]
                or last["result"].get("build_provenance", {"status": "Unspecified"})
                != metadata["build_provenance"]
            ):
                snapshot = projects.capture_run(result, data, settings, current["view"])
                previous_id = current["last_run_id"]
                current["last_run_id"] = snapshot["id"]
                if not projects.persist(run=snapshot):
                    current["last_run_id"] = previous_id
            if current["last_run_id"] and not st.session_state.get("save_error"):
                acknowledge(result)
                from model_library import reference
                from model_library_ui import use_model

                saved_run = projects.store().get_run(current["last_run_id"])
                if saved_run["fingerprint"] == fingerprint:
                    with handoff_slot:
                        use_model(
                            reference(saved_run, selected, st.session_state.project_doc["id"]),
                            "life_maintenance_handoff",
                        )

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
        help="Edits save when you press Enter or leave a field. Completed results and chart settings are saved automatically.",
    )
