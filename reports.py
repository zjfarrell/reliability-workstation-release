"""Self-contained HTML and PDF reports built exclusively from saved snapshots."""

import base64
import io
from html import escape

import numpy as np
import pandas as pd
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from adjusted_weibull import life_label
from analysis import FIT_LOCK, distribution_values, survival_chart
from fitting import fit_description
from life_data import observation_totals, rows_frame
from life_plots import CI_VIEWS
from models import MODEL_SPECS, model_notes
from snapshots import unpack


def static_chart(chart):
    """Render the same trace coordinates used in the interactive chart."""
    with FIT_LOCK:
        fig = Figure(figsize=(9, 4.5), dpi=180)
        FigureCanvasAgg(fig)
        ax = fig.subplots()
        previous = previous_x = None
        for trace in chart.data:
            if trace.type == "contour":
                cs = ax.contour(
                    np.asarray(trace.x, dtype=float),
                    np.asarray(trace.y, dtype=float),
                    np.asarray(trace.z, dtype=float),
                    levels=np.arange(
                        trace.contours.start, trace.contours.end + 0.001, trace.contours.size
                    ),
                    cmap="viridis",
                )
                ax.clabel(cs, inline=True, fontsize=7)
                continue
            if trace.type == "heatmap":
                heat = ax.pcolormesh(
                    np.asarray(trace.x, dtype=float),
                    np.asarray(trace.y, dtype=float),
                    np.asarray(trace.z, dtype=float),
                    shading="auto",
                    cmap="viridis",
                    rasterized=True,
                )
                bar = fig.colorbar(heat, ax=ax)
                bar.set_label(trace.colorbar.title.text)
                bar.set_ticks(trace.colorbar.tickvals, labels=trace.colorbar.ticktext)
                continue
            if trace.type == "bar" and trace.orientation == "h":
                ax.barh(trace.y, trace.x, color=trace.marker.color, label=trace.name)
                continue
            x, y = np.asarray(trace.x, dtype=float), np.asarray(trace.y, dtype=float)
            label = trace.name if trace.showlegend is not False else None
            if trace.type == "bar":
                ax.bar(
                    x,
                    y,
                    width=trace.width if trace.width is not None else 0.35,
                    color=trace.marker.color,
                    label=label,
                )
                continue
            if trace.fill in {"tonexty", "tonextx"}:
                raw = trace.fillcolor.removeprefix("rgba(").removesuffix(")").split(",")
                color = tuple(float(v) / 255 for v in raw[:3]) + (float(raw[3]),)
                if trace.fill == "tonextx":
                    ax.fill_betweenx(y, x, previous_x, color=color, label=label)
                else:
                    ax.fill_between(x, y, previous, color=color, label=label)
            elif trace.mode == "markers":
                symbol = {"line-ns": "|", "diamond": "D", "triangle-right": ">"}.get(
                    trace.marker.symbol, "o"
                )
                outline = (
                    {"edgecolors": trace.marker.line.color}
                    if trace.marker.line.color and symbol != "|"
                    else {}
                )
                ax.scatter(
                    x,
                    y,
                    s=28 if symbol == "o" else 75,
                    marker=symbol,
                    c=trace.marker.color,
                    label=label,
                    zorder=5,
                    **outline,
                )
            elif trace.line.width != 0:
                ax.plot(
                    x,
                    y,
                    color=trace.line.color,
                    linewidth=1.8,
                    linestyle={"dot": ":", "dash": "--", "dashdot": "-."}.get(trace.line.dash, "-"),
                    label=label,
                )
            previous = y
            previous_x = x
        for shape in chart.layout.shapes or []:
            ax.axvline(shape.x0, color="#c29553", linestyle=":", linewidth=1)
        for i, annotation in enumerate(chart.layout.annotations or []):
            ax.text(
                0.99,
                0.98 - i * 0.08,
                annotation.text,
                transform=ax.transAxes,
                ha="right",
                va="top",
                fontsize=8,
                bbox=dict(facecolor="white", edgecolor="none", alpha=0.8),
            )
        ax.set(xlabel=chart.layout.xaxis.title.text, ylabel=chart.layout.yaxis.title.text)
        if chart.layout.yaxis.type == "log":
            ax.set_yscale("log")
            ax.set_ylim(10 ** np.asarray(chart.layout.yaxis.range))
        else:
            ax.set_ylim(chart.layout.yaxis.range)
        if chart.layout.yaxis.autorange == "reversed":
            ax.invert_yaxis()
        if chart.layout.xaxis.type == "log":
            ax.set_xscale("log")
            ax.set_xlim(10 ** np.asarray(chart.layout.xaxis.range))
        else:
            ax.set_xlim(chart.layout.xaxis.range)
        if chart.layout.xaxis.tickvals is not None:
            ax.set_xticks(chart.layout.xaxis.tickvals, chart.layout.xaxis.ticktext)
            ax.minorticks_off()
        elif chart.layout.xaxis.tickformat == ".0%":
            ax.xaxis.set_major_formatter(PercentFormatter(1))
        if chart.layout.yaxis.tickvals is not None:
            ax.set_yticks(chart.layout.yaxis.tickvals)
        if chart.layout.yaxis.ticktext is not None:
            ax.set_yticklabels(chart.layout.yaxis.ticktext)
        elif chart.layout.yaxis.tickformat == ".0%":
            ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(alpha=0.15)
        crowded = (
            sum(trace.showlegend is not False and trace.type != "heatmap" for trace in chart.data)
            > 15
        )
        if crowded:
            ax.tick_params(axis="y", labelsize=8)
        ax.legend(
            loc="upper center",
            bbox_to_anchor=(0.5, -0.2),
            ncol=4 if crowded else 3,
            frameon=False,
            fontsize=8,
        )
        fig.tight_layout()
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", bbox_inches="tight")
        return buffer.getvalue()


def display(value):
    if value is None or (isinstance(value, (int, float)) and not np.isfinite(value)):
        return "-"
    if isinstance(value, (int, float)):
        return f"{value:,.5g}"
    return str(value)


def report_sections(run):
    if run["result"].get("workspace") == "system_allocation":
        from system_allocation import report_sections as allocation_sections

        return allocation_sections(run)
    if run["result"].get("workspace") == "system_comparison":
        from system_comparison import report_sections as comparison_sections

        return comparison_sections(run)
    if run["result"].get("workspace") == "system":
        from system_reliability import report_sections as system_sections

        return system_sections(run)
    if run["result"].get("workspace") == "mission":
        from mission_workspace import report_sections as mission_sections

        return mission_sections(run)
    if run["result"].get("workspace") == "physics_mechanism":
        from mechanism_models import report_sections as mechanism_sections

        return mechanism_sections(run)
    if run["result"].get("workspace") == "physics_crack":
        from crack_growth import report_sections as crack_sections

        return crack_sections(run)
    if run["result"].get("workspace") == "physics_strain":
        from strain_life import report_sections as strain_sections

        return strain_sections(run)
    if run["result"].get("workspace") == "physics":
        from fatigue import report_sections as fatigue_sections

        return fatigue_sections(run)
    if run["result"].get("workspace") == "stress_strength":
        from stress_strength import report_sections as interference_sections

        return interference_sections(run)
    if run["result"].get("workspace") == "explorer":
        from explorer import report_sections as explorer_sections

        return explorer_sections(run)
    if run["result"].get("workspace") == "maintenance":
        from maintenance import report_sections as maintenance_sections

        return maintenance_sections(run)
    if run["result"].get("workspace") == "repairable":
        from repairable import report_sections as repairable_sections

        return repairable_sections(run)
    if run["result"].get("workspace") == "planning":
        from planning import plan_report_sections

        return plan_report_sections(run)
    if run["result"].get("workspace") == "alt":
        from alt_reports import alt_report_sections

        return alt_report_sections(run)
    result = unpack(run["result"])
    data = rows_frame(run["data"])
    total, failures, censored = observation_totals(data)
    settings, view = run["settings"], run["view"]
    selected, mission = view["selected"], view["mission"]
    dist = result.fits[selected].distribution
    chart = survival_chart(
        result,
        selected,
        data,
        mission,
        settings["unit"],
        plot_view=view.get("plot_view", "Survival"),
        diagnostic_reference=view.get("diagnostic_reference", "Observed data"),
        histogram_bins=view.get("histogram_bins", 12),
        contour_span=view.get("contour_span", 1.0),
        ci_orientation=view.get("ci_orientation", "Reliability"),
        **{k: v for k, v in view.items() if k.startswith("show_")},
    )
    image = static_chart(chart)
    summary = pd.DataFrame(
        [
            ["Dataset", run["dataset_name"]],
            ["Dataset version", run["data_hash"][:12]],
            ["Observations / failures / censored", f"{total} / {failures} / {censored}"],
            ["Input rows / count handling", f"{len(data)} / {result.fits[selected].data_method}"],
            ["Time unit", settings["unit"]],
            ["Model / method", f"{selected} / {fit_description(result.fits[selected])}"],
            ["Plot view", view.get("plot_view", "Survival")],
            ["Confidence", f"{settings['confidence']}%"],
            ["Target time", display(mission)],
            ["Survival at target", f"{float(distribution_values(dist, mission)):.2%}"],
            ["B10 life", life_label(float(dist.quantile(0.1)))],
            ["Median life", life_label(float(dist.quantile(0.5)))],
        ],
        columns=["Measure", "Value"],
    )
    if (
        view.get("show_fitted_ci", True)
        and view.get("plot_view", "Survival") in (CI_VIEWS | {"Distribution probability"})
        and MODEL_SPECS[selected].curve_ci
    ):
        summary.loc[len(summary)] = [
            "Fitted confidence bounds",
            "Reliability"
            if view.get("plot_view") == "Distribution probability"
            else view.get("ci_orientation", "Reliability"),
        ]
    notes = list(result.notices) + model_notes(selected, dist)
    if settings.get("method", "MLE") != "MLE":
        notes.append(
            "Fit scores evaluate the least-squares estimates, not maximum-likelihood estimates. Confidence intervals use the library's likelihood-curvature approximation at the fitted parameters."
        )
    fixed = {
        "Weibull": ("force_beta", "shape β"),
        "Normal": ("normal_sigma", "σ"),
        "Lognormal": ("lognormal_sigma", "σ"),
    }
    if selected in fixed:
        key, label = fixed[selected]
        if settings.get(key) is not None:
            notes.append(
                f"{selected} {label} fixed at {settings[key]}; intervals are conditional on this value."
            )
    if view.get("plot_view") in {"Q–Q", "P–P"}:
        notes.append(
            f"Diagnostic reference: {view.get('diagnostic_reference', 'Observed data')}. Observed-data comparisons use censor-adjusted failure ranks; model comparisons span quantiles 0.001–0.999. The diagonal indicates agreement. These plots are not goodness-of-fit tests."
        )
    if failures < 10:
        notes.append("Fewer than 10 failures: estimates may be imprecise.")
    if mission > data.Time.max():
        notes.append("Target time exceeds the observed data: extrapolated estimate.")
    extra_tables = []
    from life_diagnostics import NOTES, VIEWS, histogram_table

    if view.get("plot_view") in VIEWS:
        notes += NOTES
        if view["plot_view"] == "Censor-aware histogram":
            hist, tail = histogram_table(data, view.get("histogram_bins", 12))
            extra_tables.append(("Censor-aware histogram", hist))
            summary.loc[len(summary)] = ["Unresolved tail mass", tail]
    from fit_quality import assess_fit
    from life_gof import current_test
    from projects import fingerprint, frame_rows

    gof = current_test(view, selected, fingerprint(frame_rows(data), settings))
    quality = assess_fit(
        result.comparison,
        selected,
        data,
        settings,
        view,
        fingerprint(frame_rows(data), settings),
        {
            "Target time": mission,
            "B10 life": float(dist.quantile(0.1)),
            "Median life": float(dist.quantile(0.5)),
        },
    )
    extra_tables.append(
        (
            "Fit quality",
            pd.DataFrame(
                [
                    ("Model comparison", quality.ranking),
                    ("Goodness of fit", quality.test_status),
                    ("Interpretation", quality.test_detail),
                    ("Observed coverage", quality.coverage),
                ]
                + [("Limitation", limit) for limit in quality.limits],
                columns=["Measure", "Value"],
            ),
        )
    )
    if gof:
        extra_tables.append(
            (
                "Goodness-of-fit tests",
                pd.DataFrame(gof["tests"]).melt(
                    id_vars="Test", var_name="Measure", value_name="Value"
                ),
            )
        )
        notes += gof["notes"]
        summary.loc[len(summary)] = [
            "Bootstrap replicates / seed",
            str(gof["replicates"]) + " / " + str(gof["seed"]),
        ]
        summary.loc[len(summary)] = [
            "Diagnostic MLE parameters (shape(s), loc, scale)",
            str(gof["parameters"]),
        ]
    return (
        summary,
        image,
        [
            ("Model comparison", result.comparison),
            ("Parameters", result.fits[selected].results),
            (f"Life estimates ({settings['unit']})", result.fits[selected].quantiles),
        ]
        + extra_tables,
        notes,
    )


def build_report(
    project_name,
    runs,
    title="Reliability report",
    notes="",
    include_data=False,
    *,
    executive=None,
    section_options=None,
    context=None,
    checked_at=None,
):
    if not runs:
        raise ValueError("Select at least one saved analysis.")
    executive = executive or {}
    section_options = section_options or {}
    context = context or {}
    styles = getSampleStyleSheet()
    with FIT_LOCK:
        if "ReportSans" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("ReportSans", font_manager.findfont("DejaVu Sans")))
            pdfmetrics.registerFont(
                TTFont(
                    "ReportSansBold",
                    font_manager.findfont(
                        font_manager.FontProperties(family="DejaVu Sans", weight="bold")
                    ),
                )
            )
    for style in styles.byName.values():
        style.fontName = (
            "ReportSansBold" if "Heading" in style.name or style.name == "Title" else "ReportSans"
        )
    styles.add(ParagraphStyle(name="SmallText", parent=styles["BodyText"], fontSize=8, leading=11))
    styles["Title"].textColor = colors.HexColor("#17332e")
    styles["Heading2"].textColor = colors.HexColor("#087f72")
    styles["Heading2"].keepWithNext = True
    story = []
    html = [
        "<!doctype html><html><head><meta charset='utf-8'><title>" + escape(title) + "</title>",
        "<style>body{font:14px Arial;color:#17332e;max-width:1000px;margin:40px auto;padding:0 25px}h1,h2{color:#087f72}table{border-collapse:collapse;width:100%;font-size:12px;margin:16px 0}td,th{padding:8px;border-bottom:1px solid #dce7df;text-align:left}th{background:#edf3f0}img{width:100%}.status{padding:10px;background:#fff4df;border-left:3px solid #b68022}.meta{font-size:12px;color:#62766d}.notes{white-space:pre-wrap}section{margin:40px 0}@media print{section{break-before:page}thead{display:table-header-group}tr,img{break-inside:avoid}body{margin:0;max-width:none}button{display:none}}</style></head><body>",
        f"<h1>{escape(title)}</h1><p>{escape(project_name)}</p>",
        "<button onclick='window.print()'>Print / Save PDF</button>",
    ]

    def paragraph(text, style="BodyText"):
        return Paragraph(escape(str(text)).replace("\n", "<br/>"), styles[style])

    def pdf_table(frame):
        cells = [
            [
                paragraph(c.replace("Anderson–Darling", "Anderson–\nDarling"), "SmallText")
                for c in frame.columns
            ]
        ]
        cells += [
            [paragraph(display(v), "SmallText") for v in row]
            for row in frame.itertuples(index=False, name=None)
        ]
        table = Table(
            cells,
            colWidths=[6.8 * inch / len(frame.columns)] * len(frame.columns),
            repeatRows=1,
            splitInRow=1,
            hAlign="LEFT",
        )
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#edf3f0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#dce7df")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return table

    def html_table(frame):
        return frame.map(display).to_html(index=False, escape=True, border=0)

    story.extend([paragraph(title, "Title"), paragraph(project_name), Spacer(1, 12)])
    if notes.strip():
        story.extend([paragraph(notes), Spacer(1, 10)])
        html.append(f"<p class='notes'>{escape(notes)}</p>")
    if any(str(v).strip() for v in executive.values()):
        from report_builder import EXECUTIVE_FIELDS

        story.append(paragraph("Executive summary", "Heading1"))
        html.append("<h2>Executive summary</h2>")
        for field in EXECUTIVE_FIELDS:
            text = executive.get(field, "").strip()
            if text:
                story.extend([paragraph(field, "Heading2"), paragraph(text), Spacer(1, 10)])
                html.extend([f"<h3>{escape(field)}</h3>", f"<p class='notes'>{escape(text)}</p>"])
        story.append(PageBreak())
    if checked_at:
        text = (
            "Source status checked "
            + checked_at
            + ". Results below remain the selected saved versions."
        )
        story.extend([paragraph(text, "SmallText"), Spacer(1, 10)])
        html.append(f"<p class='meta'>{escape(text)}</p>")
    for index, run in enumerate(runs):
        summary, image, tables, warnings = report_sections(run)
        if run.get("owner"):
            item = run["owner"]
            summary = pd.concat(
                [
                    pd.DataFrame(
                        [
                            ["Belongs to", item["kind"].title() + " · " + item["name"]],
                            ["Item revision", item.get("revision") or "—"],
                        ],
                        columns=summary.columns,
                    ),
                    summary,
                ],
                ignore_index=True,
            )
        if run.get("allocation_requirement"):
            from allocation_workflow import assessment, assessment_rows, requirement_rows

            tables.append(
                (
                    "Allocated requirement",
                    pd.DataFrame(
                        requirement_rows(run["allocation_requirement"]),
                        columns=["Requirement", "Value"],
                    ),
                )
            )
            assessed = assessment(run)
            tables.append(
                (
                    "Allocation assessment",
                    pd.DataFrame(
                        assessment_rows(assessed),
                        columns=["Measure", "Value"],
                    ),
                )
            )
            warnings = list(warnings) + [
                "Allocation assessments require representative evidence for the pinned Part revision, conditions and pass criterion. A model-based bound is approximate and conditional on the selected model; a plan alone has no observed test outcomes."
            ]
        options = section_options.get(run["id"], {})
        tables = [
            (label, frame)
            for label, frame in tables
            if options.get("tables") is None
            or label in options["tables"]
            or label in {"Allocated requirement", "Allocation assessment"}
        ]
        provenance_context = context.get(run["id"], {})
        from result_records import record_tables

        tables.extend(
            (label, pd.DataFrame(rows, columns=["Record", "Value"]))
            for label, rows in record_tables(run)
        )
        if index:
            story.append(PageBreak())
        heading = run["analysis_name"]
        provenance = f"Saved {run['created_at']} | Run {run['id']} | reliability {run['result']['package_version']}"
        story.extend(
            [
                paragraph(heading, "Heading1"),
                paragraph(provenance, "SmallText"),
                Spacer(1, 8),
                pdf_table(summary),
                Spacer(1, 12),
            ]
        )
        html.extend(
            [
                f"<section><h2>{escape(heading)}</h2><p class='meta'>{escape(provenance)}</p>",
                html_table(summary),
            ]
        )
        for notice in provenance_context.get("notices", []):
            story.append(paragraph("Status: " + notice, "SmallText"))
            html.append(f"<p class='status'>{escape('Status: ' + notice)}</p>")
        if provenance_context.get("trace"):
            trace = pd.DataFrame(provenance_context["trace"])
            # Vertical records keep full IDs legible on paper.
            story.append(paragraph("Source traceability", "Heading2"))
            html.append("<h3>Source traceability</h3>")
            for record in trace.to_dict("records"):
                frame = pd.DataFrame(
                    [(k, v) for k, v in record.items() if v], columns=["Source detail", "Value"]
                )
                story.extend([pdf_table(frame), Spacer(1, 8)])
                html.append(html_table(frame))
        if run.get("notes"):
            story.extend([paragraph(run["notes"]), Spacer(1, 8)])
            html.append(f"<p class='notes'>{escape(run['notes'])}</p>")
        for warning in warnings:
            story.append(paragraph(warning, "SmallText"))
            html.append(f"<p>{escape(warning)}</p>")
        footnote = "Failure points use censor-adjusted ranks; bottom ticks mark censored times. Density and hazard show failure times as ticks too. Fitted bands are pointwise model confidence intervals where available. Life-table bounds are on time; Quantile is the failed fraction (0.01 = B1, 0.1 = B10, 0.5 = median)."
        if run["result"].get("workspace") == "system":
            footnote = "Independent nonrepairable system with active redundancy. Available confidence intervals describe fitted-parameter uncertainty."
        if run["result"].get("workspace") == "system_allocation":
            footnote = "Design requirements, not achieved reliability. Part bounds use a Bonferroni confidence allocation; no completed tests are implied."
        if run["result"].get("workspace") == "system_comparison":
            footnote = "Shared operating age and time units. Pairwise difference intervals account for shared fit covariance; they are not simultaneous comparisons."
        if run["result"].get("workspace", "life") == "life" and run["view"].get("plot_view") in {
            "Distribution probability",
            "Censor-aware histogram",
            "Likelihood contours",
        }:
            footnote = "Family probability axes use censor-adjusted failure ranks. Histograms retain unresolved KM tail mass. Likelihood drops include right censoring and are not confidence regions. Bootstrap goodness-of-fit results, when present, record their censoring design and refitting assumptions."
        if run["result"].get("workspace") == "alt":
            footnote = "ALT assumes constant stress per unit and a common lifetime shape/spread across stress conditions. Bounds use the full fitted parameter covariance and a pointwise delta-method approximation; they exclude model-choice uncertainty. Quantile is the failed fraction (0.1 = B10)."
        elif run["result"].get("workspace") == "mission":
            footnote = "Mission predictions use the saved model and ordered profile shown here. Lifetime models use cumulative exposure; repairable models show expected failure counts. Deterministic damage is not a failure probability. Bands are pointwise parameter-confidence bounds."
        elif run["result"].get("workspace") == "physics_mechanism":
            footnote = "AF = life at use / life at test. Fixed coefficients give point estimates, not qualification confidence. Absolute projected life requires a reference life at the test conditions."
            if any(d.get("fit") for d in run["result"].get("designs", [])):
                footnote = "Fitted mechanism models use censored Weibull MLE. Life projections are characteristic life (63.2% failed); intervals are pointwise asymptotic model bounds. Mission-profile damage remains a point estimate, not a probability."
        elif run["result"].get("workspace") == "physics_crack":
            footnote = "Crack growth uses fixed properties, thin unnotched plates and zero-to-maximum constant loading. Life excludes crack initiation. A geometry-limit endpoint is not fracture."
        elif run["result"].get("workspace") == "physics_strain":
            footnote = "Specified material properties give point life estimates. Strain is amplitude in percent; life is cycles, with two reversals per cycle. SWT components are equation terms, not physical strain decomposition."
        elif run["result"].get("workspace") == "physics":
            footnote = "Fatigue uses stress amplitudes and cycle counts. Runouts are excluded from regression. Miner damage is a deterministic index, not failure probability. Bands show fitted mean stress uncertainty, not life percentiles."
        elif run["result"].get("workspace") == "stress_strength":
            footnote = "Failure probability is P(stress > strength) for independent load and capacity. Density overlap is not the failure probability. Fixed-parameter estimates exclude fitted uncertainty."
        elif run["result"].get("workspace") == "explorer":
            footnote = "Distribution scenarios use fixed parameters and point estimates. Simulation is synthetic, with a recorded seed; it is not observed reliability evidence."
        elif run["result"].get("workspace") == "maintenance":
            footnote = "Age replacement restores as good as new at failure or scheduled replacement. Cost rates are per operating time; fixed-parameter estimates exclude fitting uncertainty."
            if run["result"].get("policy", "Age replacement") != "Age replacement":
                footnote = "Minimal repairs leave age unchanged; scheduled replacement restores as good as new. Rates use operating exposure. No scheduled renewal may have an unbounded rate; no finite optimum is distinct from a realizable schedule."
        elif run["result"].get("workspace") == "repairable":
            footnote = "Points show observed failure ages at MCF estimates. Observation ends determine exposure; failure intensity is an event rate, not a survival probability. Confidence bands are pointwise, not individual-system prediction limits."
            if run["view"].get("plot_view", "").startswith("Diagnostics ·"):
                footnote = "Descriptive diagnostics of the fitted power law. Observation ends and censored tails are retained. Fitted-parameter residuals and ranks do not supply a calibrated pass/fail test."
        elif run["result"].get("workspace") == "planning":
            footnote = "Fixed-sample, exact binomial calculation. Reliability is the probability of completing the specified mission. A planned test is not evidence that the target has already been demonstrated."
            if run["result"].get("kind") == "duration":
                footnote = "Zero-failure Weibull exposure plan. Confidence is conditional on fixed shape and acceleration; fitted parameter uncertainty is excluded. A planned test is not evidence that the target has already been demonstrated."
            elif run["result"].get("kind") == "mean_life":
                footnote = "Constant-rate MTBF/MTTF calculation. Exposure is total operating time across all units, not calendar duration. A planned test is not evidence that the target has already been demonstrated."
            elif run["result"].get("kind") == "sequential":
                footnote = "Bernoulli sequential probability ratio test (Wald boundaries). Accept/reject refers to the predefined good/bad reliability levels, not a fixed-sample confidence bound. The first boundary crossing ends the test."
        # Keep reading notes with the summary instead of creating an otherwise
        # empty page after the larger two-component parameter tables.
        story.extend([Spacer(1, 8), paragraph(footnote, "SmallText")])
        # Start chart/results on a new page for consistent printable layout.
        if options.get("chart", True) or tables:
            story.extend([PageBreak(), paragraph(heading + " - results", "Heading1")])
        if options.get("chart", True):
            if run["result"].get("workspace") == "system":
                from system_canvas import printable_diagram, svg

                for diagram in ["RBD", "Fault tree"]:
                    story.extend(
                        [
                            paragraph(diagram, "Heading2"),
                            printable_diagram(run["result"]["tree"], diagram),
                            Spacer(1, 10),
                        ]
                    )
                    html.extend(["<h3>" + diagram + "</h3>", svg(run["result"]["tree"], diagram)])
            story.append(
                Image(io.BytesIO(image), width=6.8 * inch, height=3.4 * inch, kind="proportional")
            )
            html.append(
                f"<img alt='{escape(run['view'].get('plot_view', 'Survival'))} plot' src='data:image/png;base64,{base64.b64encode(image).decode()}'>"
            )
        for label, frame in tables:
            story.extend([paragraph(label, "Heading2"), pdf_table(frame), Spacer(1, 8)])
            html.extend([f"<h3>{escape(label)}</h3>", html_table(frame)])
        html.append(f"<p class='meta'>{footnote}</p>")
        if options.get("data", include_data) and run["result"].get("workspace") not in {
            "system",
            "system_comparison",
            "system_allocation",
            "mission",
            "maintenance",
            "planning",
            "stress_strength",
            "physics_strain",
            "physics_crack",
            "physics_mechanism",
        }:
            if run["result"].get("workspace") == "physics":
                frame = pd.DataFrame(
                    [
                        {"Design": curve["label"], **row}
                        for curve in unpack(run["result"]).curves
                        for row in curve["rows"]
                    ]
                )
            else:
                frame = (
                    unpack(run["result"]).sample
                    if run["result"].get("workspace") == "explorer"
                    else pd.DataFrame(run["data"])
                    if run["result"].get("workspace") == "repairable"
                    else rows_frame(run["data"])
                )
            data_label = (
                "Simulated data" if run["result"].get("workspace") == "explorer" else "Source data"
            )
            if not frame.empty:
                story.extend(
                    [
                        PageBreak(),
                        paragraph(heading + " - " + data_label.lower(), "Heading1"),
                        pdf_table(frame),
                    ]
                )
                html.extend(["<h3>" + data_label + "</h3>", html_table(frame)])
        html.append("</section>")
    html.append("</body></html>")
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=(8.5 * inch, 11 * inch),
        rightMargin=0.85 * inch,
        leftMargin=0.85 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title=title,
        author="Reliability Workstation",
    )

    def footer(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#62766d"))
        canvas.drawString(
            0.85 * inch, 0.35 * inch, "Reliability Workstation | Saved analysis report"
        )
        canvas.drawRightString(7.65 * inch, 0.35 * inch, str(doc.page))

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return "".join(html).encode("utf-8"), buffer.getvalue()
