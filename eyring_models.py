"""Specified-coefficient Eyring models with an explicit dimensionless stress basis."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from strain_life import finite
from stress_units import STRESS_TYPES, TEMPERATURE_UNITS, convert_stress

MODEL = "Generalized Eyring"
FORMS = ["Temperature only", "Temperature + power stress", "Temperature + exponential stress"]
VIEWS = [
    "Acceleration factor vs test temperature",
    "Acceleration factor vs test stress",
    "Equivalent exposure vs test temperature",
]
# Separate input banks prevent changing physical quantities from reinterpreting old values.
STRESSES = {
    "Humidity": ("rh", 60.0, 85.0, 100.0),
    "Voltage": ("voltage", 5.0, 10.0, 1.0),
    "Current": ("current", 1.0, 2.0, 1.0),
    "Current density": ("density", 2e5, 1e6, 1e5),
    "Power": ("power", 1.0, 2.0, 1.0),
    "Pressure": ("pressure", 100.0, 200.0, 100.0),
    "Force / load": ("load", 100.0, 200.0, 100.0),
    "Mechanical stress": ("stress", 100.0, 200.0, 100.0),
    "Custom": ("custom", 1.0, 2.0, 1.0),
}
SETTINGS = {
    "eyring_form": FORMS[1],
    "eyring_stress_type": "Voltage",
    "eyring_interaction": False,
    "eyring_custom_name": "Stress",
    "eyring_custom_unit": "",
}
for kind, (code, use, test, basis) in STRESSES.items():
    SETTINGS["eyring_" + code + "_unit"] = STRESS_TYPES[kind][0]
    for prefix in ["a", "b"]:
        SETTINGS.update(
            {
                prefix + "_eyring_" + code + "_use": use,
                prefix + "_eyring_" + code + "_test": test,
                prefix + "_eyring_" + code + "_basis": basis,
            }
        )
        for form in ["power", "exponential"]:
            SETTINGS[prefix + "_eyring_" + code + "_b_" + form] = -2.0 if prefix == "a" else -1.5
            SETTINGS[prefix + "_eyring_" + code + "_c_" + form] = -100.0 if prefix == "a" else -50.0
for prefix in ["a", "b"]:
    SETTINGS[prefix + "_eyring_ea"] = 0.7 if prefix == "a" else 0.55
    SETTINGS[prefix + "_eyring_alpha"] = -1.0

NOTES = [
    "Life = A T^alpha exp[Ea/(kT) + (B + C/T) g(S/S0)]. Temperature T is absolute K; Ea is eV; k = 8.617333262145e-5 eV/K. Temperature-only sets the stress term to zero. Power stress uses g(x) = ln(x); exponential stress uses g(x) = x. A cancels in life(use)/life(test).",
    "Sign convention: alpha is the exponent of T in LIFE (classical Eyring alpha = -1); negative B usually shortens life as stress rises. B and C are signed. C is in K because S/S0 is dimensionless; disabling interaction sets C = 0. No monotonic acceleration is assumed.",
    "S0 is a fixed stress normalization scale, in the same unit as S, not a reference lifetime. Coefficients apply to this specific normalization: changing units converts S and S0 together and preserves predictions; changing S0 alone changes the parameterization and generally requires new coefficients. Enter raw-stress coefficients only after converting them to this basis.",
    "Equivalent exposure = test exposure times AF; required exposure = target use exposure divided by AF. Optional use life = reference life at test conditions times AF, preserving the reference lifetime statistic under common acceleration. No absolute life is inferred without a reference. Temperature sweeps hold secondary stress fixed; stress sweeps hold temperatures fixed. Markers are entered conditions, not observed data.",
    "Specified coefficients give point estimates, not fitted confidence intervals or qualification probabilities. Defaults are illustrative, not material properties. Applicability requires the same failure mechanism and a valid stress function across test and use. One additional non-thermal stress and its temperature interaction are supported; multiple additional stresses are not included. Switch to Fit from data to estimate coefficients from observations.",
    "Formulation: NIST Engineering Statistics Handbook 8.1.5.2, https://www.itl.nist.gov/div898/handbook/apr/section1/apr152.htm. S1 in that equation is the selected function of normalized stress here. Common power and exponential special cases: section 8.1.5.3, https://www.itl.nist.gov/div898/handbook/apr/section1/apr153.htm.",
]


def stress_info(s):
    kind = s["eyring_stress_type"]
    if kind not in STRESSES:
        raise ValueError("Choose a supported Eyring stress type.")
    code = STRESSES[kind][0]
    unit = s["eyring_" + code + "_unit"]
    if unit not in STRESS_TYPES[kind]:
        raise ValueError("Choose a unit for the selected Eyring stress type.")
    name = (s["eyring_custom_name"].strip() or "Stress") if kind == "Custom" else kind
    label = (s["eyring_custom_unit"].strip() or "unitless") if kind == "Custom" else unit
    return kind, code, unit, name, label


def conditions(s, prefix):
    from mechanism_fitting import active_fit

    fitted = active_fit(s, prefix)
    coeff = fitted["coefficients"] if fitted else {}
    form = s["eyring_form"]
    if form not in FORMS:
        raise ValueError("Choose a supported Eyring form.")
    temps = [
        finite(s[prefix + "_" + side + "_temp"], side.title() + " temperature", -1e6, 1e6)
        for side in ["use", "test"]
    ]
    kelvin = convert_stress(temps, s["temp_unit"], "K")
    if min(kelvin) <= 0:
        raise ValueError("Temperatures must be above absolute zero.")
    p = {
        "form": form,
        "ea": coeff["ea"]
        if fitted
        else finite(s[prefix + "_eyring_ea"], "Activation energy", 0.0, 10.0),
        "alpha": coeff["alpha"]
        if fitted
        else finite(s[prefix + "_eyring_alpha"], "Temperature exponent", -20.0, 20.0),
        "use_temp": temps[0],
        "test_temp": temps[1],
        "use_k": float(kelvin[0]),
        "test_k": float(kelvin[1]),
        "b": 0.0,
        "c": 0.0,
        "interaction": False,
    }
    if form != FORMS[0]:
        kind, code, unit, name, label = stress_info(s)
        key = prefix + "_eyring_" + code + "_"
        power = form == FORMS[1]
        maximum = 100.0 if unit == "%RH" else 1.0 if unit == "RH fraction" else 1e15
        p.update(
            stress_type=kind,
            stress_name=name,
            stress_unit=label,
            raw_unit=unit,
            use_stress=finite(s[key + "use"], "Use " + name, 1e-12, maximum),
            test_stress=finite(s[key + "test"], "Test " + name, 1e-12, maximum),
            basis=finite(s[key + "basis"], "Stress normalization S0", 1e-12, 1e15),
            b=coeff["b"]
            if fitted
            else finite(
                s[key + "b_" + ("power" if power else "exponential")],
                "Stress coefficient B",
                -1e6,
                1e6,
            ),
            interaction=bool(s["eyring_interaction"]),
        )
        if p["interaction"]:
            p["c"] = (
                coeff["c"]
                if fitted
                else finite(
                    s[key + "c_" + ("power" if power else "exponential")],
                    "Interaction coefficient C",
                    -1e6,
                    1e6,
                )
            )
    return p


def log_af(p, test_k=None, test_stress=None):
    from mechanism_models import KB

    t = p["test_k"] if test_k is None else np.asarray(test_k)
    u = p["use_k"]
    value = p["alpha"] * (np.log(u) - np.log(t)) + p["ea"] / KB * (1 / u - 1 / t)
    if p["form"] != FORMS[0]:
        stress = p["test_stress"] if test_stress is None else np.asarray(test_stress)
        if p["form"] == FORMS[1]:
            gu = np.log(p["use_stress"]) - np.log(p["basis"])
            gt = np.log(stress) - np.log(p["basis"])
        else:
            gu = p["use_stress"] / p["basis"]
            gt = stress / p["basis"]
        value = value + p["b"] * (gu - gt) + p["c"] * (gu / u - gt / t)
    return value


def calculate(s):
    from mechanism_models import MechanismResult, checked_exp

    if s["temp_unit"] not in TEMPERATURE_UNITS:
        raise ValueError("Choose a supported temperature unit.")
    if s["unit"] not in ["hours", "days", "years"]:
        raise ValueError("Choose a supported time unit.")
    exposure = finite(s["test_exposure"], "Test exposure", 0.0, 1e15)
    target = finite(s["target_exposure"], "Target use exposure", 0.0, 1e15)
    designs = []
    rows = []
    inputs = []
    notices = []
    for prefix, label in [("a", "Design A")] + (
        [("b", "Design B")] if s["compare_enabled"] else []
    ):
        try:
            p = conditions(s, prefix)
            logratio = float(log_af(p))
            af = checked_exp(logratio, "Acceleration factor")
            equivalent = (
                checked_exp(np.log(exposure) + logratio, "Equivalent exposure") if exposure else 0.0
            )
            required = (
                checked_exp(np.log(target) - logratio, "Required test exposure") if target else 0.0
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
                checked_exp(np.log(reference) + logratio, "Projected life")
                if reference is not None
                else None
            )
        except ValueError as exc:
            raise ValueError(label + ": " + str(exc)) from None
        name = str(s[prefix + "_name"]).strip() or label
        designs.append(
            dict(
                label=label,
                name=name,
                conditions=p,
                af=af,
                equivalent=equivalent,
                required=required,
                reference=reference,
                projected=projected,
            )
        )
        attach(designs[-1], fitted, s["unit"], notices)
        rows.append(
            {
                "Design": label,
                "Name": name,
                "Acceleration factor": af,
                "Equivalent use exposure": equivalent,
                "Required test exposure": required,
                **({"Projected use life": projected} if reference is not None else {}),
            }
        )
        pairs = [
            ("Eyring form", p["form"]),
            ("Activation energy (eV)", p["ea"]),
            ("Temperature exponent alpha", p["alpha"]),
            ("Use temperature (" + s["temp_unit"] + ")", p["use_temp"]),
            ("Test temperature (" + s["temp_unit"] + ")", p["test_temp"]),
        ]
        if p["form"] != FORMS[0]:
            pairs.extend(
                [
                    ("Secondary stress", p["stress_name"]),
                    ("Stress unit", p["stress_unit"]),
                    ("Stress coefficient B", p["b"]),
                    ("Temperature interaction", "Enabled" if p["interaction"] else "Disabled"),
                    ("Interaction coefficient C (K)", p["c"]),
                    ("Normalization S0 (" + p["stress_unit"] + ")", p["basis"]),
                    ("Use stress (" + p["stress_unit"] + ")", p["use_stress"]),
                    ("Test stress (" + p["stress_unit"] + ")", p["test_stress"]),
                ]
            )
        if reference is not None:
            pairs.append(("Reference test life (" + s["unit"] + ")", reference))
        inputs.extend({"Design": label, "Input": k, "Value": v} for k, v in pairs)
        if af < 1:
            notices.append(
                label + ": AF < 1; these test conditions accelerate less than the use conditions."
            )
    return MechanismResult(
        designs,
        pd.DataFrame(rows),
        pd.DataFrame(inputs),
        notices,
        MODEL,
        s["unit"],
        s["temp_unit"],
        s["density_unit"],
        exposure,
        target,
    )


def chart(r, selected="Design A", show_comparison=True, eyring_plot_view=VIEWS[0], show_ci=True):
    designs = r.designs if show_comparison else [d for d in r.designs if d["label"] == selected]
    stress_sweep = eyring_plot_view == VIEWS[1] and designs[0]["conditions"]["form"] != FORMS[0]
    equivalent = eyring_plot_view == VIEWS[2]
    if stress_sweep:
        p = designs[0]["conditions"]
        low = (
            min(min(d["conditions"]["use_stress"], d["conditions"]["test_stress"]) for d in designs)
            * 0.5
        )
        high = (
            max(max(d["conditions"]["use_stress"], d["conditions"]["test_stress"]) for d in designs)
            * 1.5
        )
        if p["stress_type"] == "Humidity":
            high = min(high, 100.0 if p["raw_unit"] == "%RH" else 1.0)
        x = np.linspace(low, high, 301)
        xlabel = p["stress_name"] + " at test (" + p["stress_unit"] + ")"
    else:
        low = max(
            1e-12,
            min(min(d["conditions"]["use_k"], d["conditions"]["test_k"]) for d in designs) - 10.0,
        )
        high = max(max(d["conditions"]["use_k"], d["conditions"]["test_k"]) for d in designs) + 20.0
        k = np.linspace(low, high, 301)
        x = convert_stress(k, "K", r.temp_unit)
        xlabel = "Test temperature (" + r.temp_unit + ")"
    fig = go.Figure()
    ys = []
    colors = {"Design A": "#276b9a", "Design B": "#be7539"}
    for d in designs:
        p = d["conditions"]
        logs = log_af(p, test_stress=x) if stress_sweep else log_af(p, test_k=k)
        if equivalent and r.test_exposure > 0:
            logs = logs + np.log(r.test_exposure)
        if show_ci:
            from mechanism_fitting import add_band

            ys.extend(
                add_band(
                    fig,
                    d,
                    x,
                    logs,
                    test_stress=x if stress_sweep else None,
                    test_k=None if stress_sweep else k,
                    equivalent=equivalent,
                    exposure=r.test_exposure,
                )
            )
        valid = np.isfinite(logs) & (np.abs(logs) < np.log(1e300))
        y = (
            np.exp(logs[valid])
            if not equivalent or r.test_exposure > 0
            else np.zeros(np.count_nonzero(valid))
        )
        query = d["equivalent"] if equivalent else d["af"]
        point = p["test_stress"] if stress_sweep else p["test_temp"]
        fig.add_trace(
            go.Scatter(
                x=np.asarray(x[valid]),
                y=y,
                mode="lines",
                name=d["label"] + " · " + d["name"],
                line_color=colors[d["label"]],
            )
        )
        fig.add_trace(
            go.Scatter(
                x=np.array([point]),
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
        xaxis=dict(title=xlabel, range=[float(x[0]), float(x[-1])]),
        yaxis=dict(
            title="Equivalent use exposure (" + r.unit + ")"
            if equivalent
            else "Acceleration factor · life(use) / life(test)",
            type="log" if use_log else "linear",
            range=yrange,
        ),
    )
    return fig
