"""Named thermal, humidity and electromigration acceleration models."""

from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from eyring_models import MODEL as EYRING_MODEL
from eyring_models import SETTINGS as EYRING_SETTINGS
from mechanism_fitting import SETTINGS as MECHANISM_FIT_SETTINGS
from mechanism_fitting import VIEW as MECHANISM_FIT_VIEW
from mission_profiles import SETTINGS as MISSION_SETTINGS
from strain_life import finite
from stress_units import TEMPERATURE_UNITS, convert_stress
from thermal_fitting import SETTINGS as THERMAL_FIT_SETTINGS

KB = 8.617333262145e-5  # eV/K, SI-defined Boltzmann constant / elementary charge
THERMAL_MODELS = ["Thermal Coffin–Manson", "Norris–Landzberg"]

MODELS = ["Arrhenius", "Hallberg–Peck", "Black’s equation"] + THERMAL_MODELS + [EYRING_MODEL]
CODES = dict(zip(MODELS, ["arrhenius", "peck", "black"], strict=False))
DENSITY_UNITS = ["A/cm²", "A/mm²", "A/m²"]
SETTINGS = {
    "unit": "hours",
    "temp_unit": "°C",
    "density_unit": "A/cm²",
    "mechanism": "Arrhenius",
    "compare_enabled": False,
    "test_exposure": 1000.0,
    "target_exposure": 10000.0,
    "reference_enabled": False,
    "thermal_temp_unit": "°C",
    "thermal_test_cycles": 1000.0,
    "thermal_target_cycles": 10000.0,
    "thermal_reference_enabled": False,
}
for prefix, ea in [("a", 0.7), ("b", 0.55)]:
    SETTINGS.update(
        {
            prefix + "_name": "Baseline" if prefix == "a" else "Alternative",
            prefix + "_use_temp": 25.0,
            prefix + "_test_temp": 85.0,
            prefix + "_use_rh": 60.0,
            prefix + "_test_rh": 85.0,
            prefix + "_use_j": 2e5,
            prefix + "_test_j": 1e6,
            prefix + "_ea_arrhenius": ea,
            prefix + "_ea_peck": ea,
            prefix + "_ea_black": ea,
            prefix + "_n_peck": 3.0 if prefix == "a" else 2.7,
            prefix + "_n_black": 2.0 if prefix == "a" else 1.8,
            prefix + "_reference_life": 1000.0 if prefix == "a" else 1400.0,
        }
    )
for prefix in ["a", "b"]:
    SETTINGS.update(
        {
            prefix + "_thermal_use_min": 20.0,
            prefix + "_thermal_use_max": 60.0,
            prefix + "_thermal_test_min": -40.0,
            prefix + "_thermal_test_max": 125.0,
            prefix + "_thermal_use_frequency": 1 / 24,
            prefix + "_thermal_test_frequency": 2.0,
            prefix + "_thermal_n_cm": 2.0 if prefix == "a" else 2.3,
            prefix + "_thermal_n_nl": 1.9 if prefix == "a" else 2.65,
            prefix + "_thermal_m": 1 / 3 if prefix == "a" else 0.136,
            prefix + "_thermal_ea": 1414 * KB if prefix == "a" else 2185 * KB,
            prefix + "_thermal_reference_cycles": 1000.0 if prefix == "a" else 1400.0,
        }
    )

SETTINGS.update(MECHANISM_FIT_SETTINGS)
SETTINGS.update(THERMAL_FIT_SETTINGS)
SETTINGS.update(MISSION_SETTINGS)
SETTINGS.update(EYRING_SETTINGS)
VIEW = {
    "thermal_fit_diagnostics": False,
    "thermal_fit_points": True,
    "thermal_fit_ci": True,
    "mission_plot": "Equivalent exposure by block",
    "eyring_plot_view": "Acceleration factor vs test temperature",
    "thermal_plot_view": "Cycle AF vs test temperature range",
    "selected": "Design A",
    "plot_view": "Acceleration factor vs test temperature",
    "show_comparison": True,
}
VIEW.update(MECHANISM_FIT_VIEW)
NOTES = [
    "AF = life at use / life at test. Arrhenius: AF = exp[(Ea/k)(1/Tuse - 1/Ttest)], with absolute temperatures in K and k = 8.617333262145e-5 eV/K. Ea is entered in eV.",
    "Hallberg-Peck multiplies the Arrhenius factor by (RHtest/RHuse)^n. Relative humidity inputs are percent RH, greater than zero and at most 100. This is the power-law humidity form, not a model for condensation or moisture ingress transients.",
    "Black multiplies the Arrhenius factor by (Jtest/Juse)^n. J is conductor current density, not current; both inputs use the selected density unit. Temperature should represent the failure site, including self-heating where relevant.",
    "Equivalent use exposure = test exposure times AF; required test exposure = target use exposure divided by AF. These are constant-condition exposure equivalents, not demonstrated survival or qualification confidence. AF below one is valid and means slower degradation at the entered test conditions.",
    "Optional projected use life = supplied reference life at test conditions times AF. It preserves the lifetime statistic represented by that reference, assuming common acceleration. No absolute life is inferred without a reference life. Curves vary only test temperature; use temperature and secondary stress pairs stay fixed.",
    "Coefficients are specified point values. Defaults are illustrative and are not universal material constants. No observed data, confidence intervals, failure probabilities or combined-mechanism damage are inferred. Use a model and coefficients appropriate to the same dominant failure mechanism at test and use.",
    "Arrhenius and electromigration forms: NIST Engineering Statistics Handbook, sections 8.1.5.1 and 8.1.5.3. Hallberg-Peck: ECSS digital reliability handbook draft, wear-out failures of EEE components. Thermal cycling is available as separate named models. Generalized Eyring forms are available as a separate named model.",
]


def log_acceleration(model, ea, n, use_k, test_k, use_stress=1.0, test_stress=1.0):
    value = ea / KB * (1 / np.asarray(use_k) - 1 / np.asarray(test_k))
    if model != "Arrhenius":
        value = value + n * (np.log(test_stress) - np.log(use_stress))
    return value


def checked_exp(value, label):
    if not np.isfinite(value) or abs(value) > np.log(1e300):
        raise ValueError(label + " is outside the supported numerical range.")
    return float(np.exp(value))


def conditions(s, prefix):
    model = s["mechanism"]
    code = CODES[model]
    from mechanism_fitting import active_fit

    fitted = active_fit(s, prefix)
    ea = (
        fitted["coefficients"]["ea"]
        if fitted
        else finite(s[prefix + "_ea_" + code], "Activation energy", 0.0, 10.0)
    )
    n = (
        fitted["coefficients"].get("n", 0.0)
        if fitted
        else (
            finite(s[prefix + "_n_" + code], "Stress exponent", 0.0, 20.0)
            if model != "Arrhenius"
            else 0.0
        )
    )
    temps = [
        finite(s[prefix + "_" + side + "_temp"], side.title() + " temperature", -1e6, 1e6)
        for side in ["use", "test"]
    ]
    kelvin = convert_stress(temps, s["temp_unit"], "K")
    if min(kelvin) <= 0:
        raise ValueError("Temperatures must be above absolute zero.")
    values = [1.0, 1.0]
    if model == "Hallberg–Peck":
        values = [
            finite(s[prefix + "_" + side + "_rh"], side.title() + " humidity (%RH)", 1e-9, 100.0)
            for side in ["use", "test"]
        ]
    elif model == "Black’s equation":
        values = [
            finite(s[prefix + "_" + side + "_j"], side.title() + " current density", 1e-12, 1e15)
            for side in ["use", "test"]
        ]
    return {
        "fit_stress_unit": s["density_unit"] if model == "Black’s equation" else "%RH",
        "ea": ea,
        "n": n,
        "use_temp": temps[0],
        "test_temp": temps[1],
        "use_k": float(kelvin[0]),
        "test_k": float(kelvin[1]),
        "use_stress": values[0],
        "test_stress": values[1],
    }


@dataclass
class MechanismResult:
    designs: list
    comparison: pd.DataFrame
    parameters: pd.DataFrame
    notices: list
    mechanism: str
    unit: str
    temp_unit: str
    density_unit: str
    test_exposure: float
    target_exposure: float
    workspace: str = "physics_mechanism"
    mission: dict | None = None


def calculate(s):
    result = _calculate_conditions(s)
    if s.get("mission_enabled", False):
        from mission_profiles import calculate as mission_calculate

        result.mission = mission_calculate(s, result)
    return result


def _calculate_conditions(s):
    if s["mechanism"] == EYRING_MODEL:
        from eyring_models import calculate as eyring_calculate

        return eyring_calculate(s)
    if s["mechanism"] in THERMAL_MODELS:
        from thermal_cycling import calculate as thermal_calculate

        return thermal_calculate(s)
    if s["mechanism"] not in MODELS:
        raise ValueError("Choose a supported mechanism model.")
    if s["temp_unit"] not in TEMPERATURE_UNITS or s["density_unit"] not in DENSITY_UNITS:
        raise ValueError("Choose supported temperature and current-density units.")
    if s["unit"] not in ["hours", "days", "years"]:
        raise ValueError("Choose a supported time unit.")
    exposure = finite(s["test_exposure"], "Test exposure", 0.0, 1e15)
    target = finite(s["target_exposure"], "Target use exposure", 0.0, 1e15)
    designs = []
    rows = []
    params = []
    notices = []
    for prefix, label in [("a", "Design A")] + (
        [("b", "Design B")] if s["compare_enabled"] else []
    ):
        try:
            p = conditions(s, prefix)
            logaf = float(
                log_acceleration(
                    s["mechanism"],
                    p["ea"],
                    p["n"],
                    p["use_k"],
                    p["test_k"],
                    p["use_stress"],
                    p["test_stress"],
                )
            )
            af = checked_exp(logaf, "Acceleration factor")
            equivalent = (
                checked_exp(np.log(exposure) + logaf, "Equivalent exposure") if exposure else 0.0
            )
            required = (
                checked_exp(np.log(target) - logaf, "Required test exposure") if target else 0.0
            )
            from mechanism_fitting import active_fit, attach, prediction

            fitted = active_fit(s, prefix)
            reference = (
                prediction(fitted, p, "test", s["unit"])[0]
                if fitted
                else (
                    finite(s[prefix + "_reference_life"], "Reference life", 1e-12, 1e15)
                    if s["reference_enabled"]
                    else None
                )
            )
            projected = (
                checked_exp(np.log(reference) + logaf, "Projected life")
                if reference is not None
                else None
            )
        except ValueError as exc:
            raise ValueError(label + ": " + str(exc)) from None
        name = str(s[prefix + "_name"]).strip() or label
        designs.append(
            {
                "label": label,
                "name": name,
                "conditions": p,
                "af": af,
                "equivalent": equivalent,
                "required": required,
                "reference": reference,
                "projected": projected,
            }
        )
        attach(designs[-1], fitted, s["unit"], notices)
        rows.append(
            {
                "Design": label,
                "Name": name,
                "Acceleration factor": af,
                "Equivalent use exposure": equivalent,
                "Required test exposure": required,
                "Projected use life": projected,
            }
        )
        pairs = [
            ("Activation energy (eV)", p["ea"]),
            ("Use temperature (" + s["temp_unit"] + ")", p["use_temp"]),
            ("Test temperature (" + s["temp_unit"] + ")", p["test_temp"]),
        ]
        if s["mechanism"] != "Arrhenius":
            unit = "%RH" if s["mechanism"] == "Hallberg–Peck" else s["density_unit"]
            pairs.extend(
                [
                    ("Stress exponent n", p["n"]),
                    ("Use secondary stress (" + unit + ")", p["use_stress"]),
                    ("Test secondary stress (" + unit + ")", p["test_stress"]),
                ]
            )
        if reference is not None:
            pairs.append(("Reference test life (" + s["unit"] + ")", reference))
        params.extend({"Design": label, "Input": key, "Value": value} for key, value in pairs)
        if af < 1:
            notices.append(
                label + ": AF < 1; these test conditions accelerate less than the use conditions."
            )
    comparison = pd.DataFrame(rows)
    if not any(d["reference"] is not None for d in designs):
        comparison = comparison.drop(columns="Projected use life")
    return MechanismResult(
        designs,
        comparison,
        pd.DataFrame(params),
        notices,
        s["mechanism"],
        s["unit"],
        s["temp_unit"],
        s["density_unit"],
        exposure,
        target,
    )


def chart(
    r,
    selected="Design A",
    plot_view=VIEW["plot_view"],
    show_comparison=True,
    thermal_plot_view=VIEW["thermal_plot_view"],
    eyring_plot_view=VIEW["eyring_plot_view"],
    mission_plot=VIEW["mission_plot"],
    thermal_fit_diagnostics=False,
    thermal_fit_points=True,
    thermal_fit_ci=True,
    mechanism_fit_diagnostics=False,
    mechanism_fit_points=True,
    mechanism_fit_ci=True,
):
    if r.mission is not None:
        from mission_profiles import chart as mission_chart

        return mission_chart(
            r.mission, selected=selected, show_comparison=show_comparison, mission_plot=mission_plot
        )
    if (
        r.mechanism not in THERMAL_MODELS
        and mechanism_fit_diagnostics
        and any(d.get("fit") and (show_comparison or d["label"] == selected) for d in r.designs)
    ):
        from mechanism_fitting import diagnostic

        return diagnostic(r, selected, show_comparison, mechanism_fit_points)
    if r.mechanism == EYRING_MODEL:
        from eyring_models import chart as eyring_chart

        return eyring_chart(
            r,
            selected=selected,
            show_comparison=show_comparison,
            eyring_plot_view=eyring_plot_view,
            show_ci=mechanism_fit_ci,
        )
    if r.mechanism in THERMAL_MODELS:
        from thermal_cycling import chart as thermal_chart

        if thermal_fit_diagnostics and any(
            d.get("fit") and (show_comparison or d["label"] == selected) for d in r.designs
        ):
            from thermal_fitting import diagnostic

            return diagnostic(r, selected, show_comparison, thermal_fit_points)
        return thermal_chart(
            r,
            selected=selected,
            show_comparison=show_comparison,
            thermal_plot_view=thermal_plot_view,
            show_ci=thermal_fit_ci,
        )
    designs = r.designs if show_comparison else [d for d in r.designs if d["label"] == selected]
    fig = go.Figure()
    colors = {"Design A": "#276b9a", "Design B": "#be7539"}
    ys = []
    low = max(
        1.0, min(min(d["conditions"]["use_k"], d["conditions"]["test_k"]) for d in designs) - 10.0
    )
    high = max(max(d["conditions"]["use_k"], d["conditions"]["test_k"]) for d in designs) + 20.0
    k = np.linspace(low, high, 301)
    x = convert_stress(k, "K", r.temp_unit)
    equivalent = plot_view == "Equivalent exposure vs test temperature"
    for d in designs:
        p = d["conditions"]
        logs = log_acceleration(
            r.mechanism, p["ea"], p["n"], p["use_k"], k, p["use_stress"], p["test_stress"]
        )
        if equivalent and r.test_exposure > 0:
            logs = logs + np.log(r.test_exposure)
        if mechanism_fit_ci:
            from mechanism_fitting import add_band

            ys.extend(
                add_band(fig, d, x, logs, test_k=k, equivalent=equivalent, exposure=r.test_exposure)
            )
        valid = np.isfinite(logs) & (np.abs(logs) < np.log(1e300))
        y = (
            np.exp(logs[valid])
            if not equivalent or r.test_exposure > 0
            else np.zeros(np.count_nonzero(valid))
        )
        fig.add_trace(
            go.Scatter(
                x=np.asarray(x[valid]),
                y=y,
                mode="lines",
                name=d["label"] + " · " + d["name"],
                line_color=colors[d["label"]],
            )
        )
        query = d["equivalent"] if equivalent else d["af"]
        fig.add_trace(
            go.Scatter(
                x=np.array([p["test_temp"]]),
                y=np.array([query]),
                mode="markers",
                name=d["label"] + " · Entered test",
                showlegend=False,
                marker=dict(color=colors[d["label"]], symbol="diamond", size=9),
            )
        )
        ys.extend(y)
        ys.append(query)
    use_log = not equivalent or r.test_exposure > 0
    yrange = [np.log10(min(ys)) - 0.1, np.log10(max(ys)) + 0.1] if use_log else [0, 1]
    fig.update_layout(
        template="plotly_white",
        height=470,
        margin=dict(l=10, r=15, t=20, b=10),
        legend=dict(orientation="h", y=-0.22),
        xaxis=dict(
            title="Test temperature (" + r.temp_unit + ")", range=[float(x[0]), float(x[-1])]
        ),
        yaxis=dict(
            title="Equivalent use exposure (" + r.unit + ")"
            if equivalent
            else "Acceleration factor · life(use) / life(test)",
            type="log" if use_log else "linear",
            range=yrange,
        ),
    )
    return fig


def prepare_alt(doc, source):
    """Create or reopen a linked ALT draft without altering existing ALT analyses."""
    from projects import identifier, new_analysis

    s = source["settings"]
    model = s["mechanism"]
    if model == EYRING_MODEL:
        raise ValueError(
            "Fitting generalized Eyring coefficients is not available in the current ALT workflow."
        )
    if model in THERMAL_MODELS:
        raise ValueError(
            "Fitting thermal-cycle coefficients is not available in the current ALT workflow."
        )
    links = source.setdefault("mechanism_alt", {})
    existing = next((a for a in doc["analyses"] if a["id"] == links.get(model)), None)
    if existing is not None:
        doc["active_analysis"] = existing["id"]
        return existing
    # Validate the chosen design before creating a physically labelled draft.
    p = conditions(s, "a" if source["view"]["selected"] == "Design A" else "b")
    dual = model != "Arrhenius"
    kind = "alt_dual" if dual else "alt"
    dataset_id = identifier()
    analysis = new_analysis(dataset_id, model + " · fitted data", kind)
    from organization import inherit

    inherit(doc, analysis, source["id"])
    analysis["settings"].update(
        unit=s["unit"],
        stress_type="Temperature",
        stress_unit=s["temp_unit"],
        stress_name="Temperature",
        models=[
            "Weibull / " + ("Power Exponential" if dual else "Exponential"),
            "Lognormal / " + ("Power Exponential" if dual else "Exponential"),
        ],
    )
    analysis["view"].update(use_stress=p["use_temp"], selected=analysis["settings"]["models"][0])
    if dual:
        peck = model == "Hallberg–Peck"
        analysis["settings"].update(
            stress_type2="Humidity" if peck else "Current density",
            stress_unit2="%RH" if peck else s["density_unit"],
            stress_name2="Humidity" if peck else "Current density",
        )
        analysis["view"]["use_stress2"] = p["use_stress"]
    doc["datasets"].append(
        {"id": dataset_id, "name": model + " test observations", "rows": [], "workspace": kind}
    )
    doc["analyses"].append(analysis)
    links[model] = analysis["id"]
    doc["active_analysis"] = analysis["id"]
    return analysis


def physical_parameters(model, stress_unit, stress_unit2=None):
    """Linear reparameterization of existing ALT estimates and intervals."""
    if stress_unit not in TEMPERATURE_UNITS:
        return None, pd.DataFrame()
    relationship = model.relationship
    if relationship == "Exponential" and stress_unit2 is None:
        name = "Arrhenius"
    elif relationship == "Power Exponential" and stress_unit2 in ["%RH", "RH fraction"]:
        name = "Hallberg–Peck"
    elif relationship == "Power Exponential" and stress_unit2 in DENSITY_UNITS:
        name = "Black’s equation"
    else:
        return None, pd.DataFrame()
    rows = []
    for key, title, unit, scale in [("a", "Activation energy Ea", "eV", KB)] + (
        [("n", "Stress exponent n", "dimensionless", -1.0)] if stress_unit2 else []
    ):
        original = model.results.set_index("Parameter").loc[key]
        lo, hi = original["Lower CI"] * scale, original["Upper CI"] * scale
        rows.append(
            {
                "Parameter": title,
                "Unit": unit,
                "Point Estimate": model.parameters[key] * scale,
                "Standard Error": original["Standard Error"] * abs(scale),
                "Lower CI": min(lo, hi),
                "Upper CI": max(lo, hi),
            }
        )
    return name, pd.DataFrame(rows)


def pack_result(r):
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{
            k: table(getattr(r, k))
            if k in {"comparison", "parameters"}
            else deepcopy(getattr(r, k))
            for k in MechanismResult.__dataclass_fields__
        },
    }


def unpack_result(payload):
    from snapshots import restore_table

    return MechanismResult(
        **{
            k: restore_table(payload[k])
            if k in {"comparison", "parameters"}
            else deepcopy(payload[k])
            for k in MechanismResult.__dataclass_fields__
            if k in payload
        }
    )


def result_notes(r):
    notes = _model_notes(r)
    if any(d.get("fit") for d in r.designs):
        from mission_profiles import NOTES as mission_notes

        if r.mechanism in THERMAL_MODELS:
            from thermal_fitting import NOTES as fit_notes

            equations = [notes[0 if r.mechanism == THERMAL_MODELS[0] else 1]]
        else:
            from mechanism_fitting import NOTES as fit_notes

            equations = (
                notes[:3]
                if r.mechanism == EYRING_MODEL
                else [notes[0]]
                + (
                    [notes[1 if r.mechanism == "Hallberg–Peck" else 2]]
                    if r.mechanism != "Arrhenius"
                    else []
                )
            )
        return equations + fit_notes + (mission_notes if r.mission is not None else [])
    if r.mission is not None:
        from mission_profiles import NOTES as mission_notes

        if r.mechanism in THERMAL_MODELS:
            notes = [notes[0 if r.mechanism == THERMAL_MODELS[0] else 1], notes[6]]
        elif r.mechanism == EYRING_MODEL:
            notes = [notes[i] for i in [0, 1, 2, 5]]
        else:
            notes = (
                [notes[0]]
                + (
                    [notes[1 if r.mechanism == "Hallberg–Peck" else 2]]
                    if r.mechanism != "Arrhenius"
                    else []
                )
                + [notes[6]]
            )
        return notes + mission_notes
    return notes


def _model_notes(r):
    if r.mechanism == EYRING_MODEL:
        from eyring_models import NOTES as eyring_notes

        return eyring_notes
    if r.mechanism in THERMAL_MODELS:
        from thermal_cycling import NOTES as thermal_notes

        return thermal_notes
    return NOTES


def report_sections(run):
    from reports import static_chart

    r = unpack_result(run["result"])
    summary = pd.DataFrame(
        [
            ["Model", r.mechanism],
            ["Coefficient source", "Specified; point estimates only"],
            ["Exposure unit", r.unit],
            ["Test exposure", r.test_exposure],
            ["Target use exposure", r.target_exposure],
        ],
        columns=["Measure", "Value"],
    )
    comparison = r.comparison.drop(columns="Name").melt(
        id_vars="Design", var_name="Measure", value_name="Value"
    )
    tables = [("Design comparison", comparison), ("Coefficients and conditions", r.parameters)]
    if r.mission is not None:
        from mission_profiles import report_tables

        summary = pd.DataFrame(
            [
                ["Model", r.mechanism],
                ["Analysis", "Mission profile"],
                ["Exposure unit", r.unit],
                ["Profile repetitions", r.mission["repetitions"]],
            ],
            columns=["Measure", "Value"],
        )
        tables = report_tables(r.mission) + [
            ("Coefficients and reference conditions", r.parameters)
        ]
    for d in r.designs:
        if d.get("fit"):
            summary.loc[len(summary)] = [
                d["label"] + " coefficient source",
                "Weibull MLE (" + str(d["fit"]["confidence"]) + "% CI)",
            ]
            tables.extend(
                [
                    (d["label"] + " fitted coefficients", pd.DataFrame(d["fit"]["parameters"])),
                    (d["label"] + " life predictions", pd.DataFrame(d["predictions"])),
                ]
            )
            if r.mechanism in THERMAL_MODELS:
                from thermal_fitting import frame

                tables.append(
                    (
                        d["label"] + " thermal observations (temperatures in " + r.temp_unit + ")",
                        frame(d["fit"]["rows"], r.temp_unit),
                    )
                )
            else:
                from mechanism_fitting import observation_frame

                unit = d["conditions"].get(
                    "raw_unit", r.density_unit if r.mechanism == "Black’s equation" else "%RH"
                )
                title = (
                    d["label"]
                    + " observations (time: "
                    + r.unit
                    + "; temperature: "
                    + r.temp_unit
                    + ("; stress: " + unit if d["fit"]["spec"]["kind"] else "")
                    + ")"
                )
                tables.append((title, observation_frame(r, d)))
    if any(d.get("fit") for d in r.designs):
        summary.loc[summary.Measure == "Coefficient source", "Value"] = (
            "See per-design sources below"
        )
    return summary, static_chart(chart(r, **run["view"])), tables, r.notices + result_notes(r)
