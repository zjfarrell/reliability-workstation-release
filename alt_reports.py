"""ALT report sections reconstructed from immutable saved numerical results."""

import numpy as np
import pandas as pd

from adjusted_weibull import life_label
from alt import outside_test_region, prediction_table, stress_summary, use_condition
from alt_plots import alt_chart
from analysis import distribution_values, fitted_survival_bounds
from estimates import confidence_label, parse_percentiles
from life_data import observation_totals, rows_frame
from mechanism_models import physical_parameters
from snapshots import unpack
from stress_units import TEMPERATURE_UNITS, stress_label, unit_label


def alt_report_sections(run):
    from reports import display, static_chart

    result = unpack(run["result"])
    settings, view = run["settings"], run["view"]
    data = rows_frame(run["data"])
    total, failures, censored = observation_totals(data)
    model = result.fits[view["selected"]]
    dual = result.stress_unit2 is not None
    use = use_condition(result, view)
    first = use[0] if dual else use
    labels = {**settings, "stress_unit": result.stress_unit, "stress_unit2": result.stress_unit2}
    display_unit = unit_label(labels)
    display_unit2 = unit_label(labels, True) if dual else None
    dist = model.distribution(use, result.confidence)
    survival = float(distribution_values(dist, view["mission"]))
    interval = "Unavailable"
    if model.covariance is not None and view["mission"] > 0:
        lo, hi = fitted_survival_bounds(dist, np.repeat(view["mission"], 2), result.confidence)
        if np.isfinite([lo[0], hi[0]]).all():
            interval = f"{lo[0]:.2%}–{hi[0]:.2%}"
    summary = pd.DataFrame(
        [
            [
                "Workspace",
                "Accelerated life testing / " + ("dual stress" if dual else "single stress"),
            ],
            ["Dataset", run["dataset_name"]],
            ["Dataset version", run["data_hash"][:12]],
            ["Observations / failures / censored", f"{total} / {failures} / {censored}"],
            ["Model / method", f"{model.name} / MLE / {model.optimizer}"],
            ["Time unit", settings["unit"]],
            ["Stress", stress_label(labels)],
            [
                "Use stress (entered / calculation)",
                f"{view['use_stress']:g} {display_unit} / {first:g} "
                + ("K" if result.stress_unit in TEMPERATURE_UNITS else display_unit),
            ],
            *(
                [
                    ["Stress 2", stress_label(labels, True)],
                    [
                        "Use stress 2 (entered / calculation)",
                        f"{view['use_stress2']:g} {display_unit2} / {use[1]:g} "
                        + ("K" if result.stress_unit2 in TEMPERATURE_UNITS else display_unit2),
                    ],
                ]
                if dual
                else []
            ),
            ["Confidence", confidence_label(result.confidence)],
            ["Plot view", view["plot_view"]],
            ["Target time", display(view["mission"])],
            ["Survival at target", f"{survival:.2%}"],
            ["Survival confidence interval", interval],
            ["B10 life", life_label(float(dist.quantile(0.1)))],
            ["Median life", life_label(float(dist.quantile(0.5)))],
            ["Mean life", life_label(float(dist.mean))],
        ],
        columns=["Measure", "Value"],
    )
    notes = list(result.notices)
    if result.stress_unit in TEMPERATURE_UNITS or result.stress_unit2 in TEMPERATURE_UNITS:
        notes.append(
            "Temperature coefficients use Kelvin; source-data temperatures retain the entered unit."
        )
    if outside_test_region(data, view):
        notes.append(
            "Use condition is outside the tested stress "
            + ("pair region" if dual else "range")
            + ": extrapolated prediction."
        )
    if dual:
        notes.append(
            "Stress pairs are ordered: stress 1 / stress 2. Power Exponential applies Exponential to stress 1 and Power to stress 2."
        )
        if view["plot_view"] == "Life heatmap":
            notes.append(
                "Heatmap color shows median life; markers show test and use conditions. Use-condition confidence bounds are tabulated below."
            )
    if model.family == "Normal":
        negative = float(dist.CDF(xvals=0, show_plot=False))
        if negative > 0.00005:
            notes.append(
                f"Normal model assigns {negative:.2%} probability to negative life at the use condition."
            )
    if failures < 10:
        notes.append("Fewer than 10 failures: ALT estimates may be imprecise.")
    if model.covariance is None:
        notes.append("Parameter and prediction confidence intervals are unavailable for this fit.")
    notes.append(
        "Acceleration factor is the characteristic-life ratio between use and test stress; it is not a guaranteed lifetime multiplier."
    )
    names = {"Stress": stress_label(labels), "stress": stress_label(labels)}
    if dual:
        names.update(
            {"Stress2": stress_label(labels, True), "stress 2": stress_label(labels, True)}
        )
    tables = [
        ("Model comparison", result.comparison),
        ("ALT parameters", model.results),
        (
            f"Use-condition life estimates ({settings['unit']})",
            prediction_table(
                model,
                use,
                result.confidence,
                parse_percentiles(view.get("life_percentiles", "10, 50, 90")),
            ),
        ),
        (
            "Stress-level summary",
            stress_summary(
                model, data, result.stress_unit, use, result.confidence, result.stress_unit2
            ).rename(columns=names),
        ),
        ("Stress-level fit diagnostics", model.diagnostics.rename(columns=names)),
    ]
    physical_name, physical_table = physical_parameters(
        model, result.stress_unit, result.stress_unit2
    )
    if physical_name:
        tables.append((physical_name + " physical parameters", physical_table))
        notes.append(
            "The named physical form is a reparameterization of the fitted stress-life equation; it does not establish the failure mechanism. Ea is in eV and the physical exponent is minus the fitted power exponent. Negative coefficients require reviewing the stress trend."
        )
    return summary, static_chart(alt_chart(result, model.name, data, settings, view)), tables, notes
