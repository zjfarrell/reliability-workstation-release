"""Fixed-property strain-life fatigue with stable amplitude and life inversion."""

from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.optimize import brentq

METHODS = ["None", "Morrow", "Modified Morrow", "SWT"]
SETTINGS = {
    "unit": "MPa",
    "compare_enabled": False,
    "correction": "None",
    "input_mode": "Strain amplitude",
    "strain_percent": 0.5,
    "stress_amplitude": 400.0,
    "strain_mean_stress": 0.0,
}
PARAMETERS = {
    "E": "Elastic modulus E",
    "sigma_f": "Fatigue strength coefficient σ′f",
    "epsilon_f": "Fatigue ductility coefficient ε′f",
    "b": "Elastic exponent b",
    "c": "Plastic exponent c",
    "K": "Cyclic strength coefficient K′",
    "n": "Cyclic hardening exponent n′",
}
for p, values in [
    ("a", [210000.0, 1000.0, 0.5, -0.1, -0.6, 1200.0, 0.2]),
    ("b", [200000.0, 1250.0, 0.65, -0.09, -0.55, 1400.0, 0.18]),
]:
    SETTINGS[p + "_name"] = "Material " + p.upper()
    SETTINGS.update({p + "_" + k: v for k, v in zip(PARAMETERS, values, strict=False)})
VIEW = {
    "selected": "Design A",
    "plot_view": "Strain–life curve",
    "show_comparison": True,
    "show_components": True,
}
NOTES = [
    "Coffin-Manson-Basquin: strain amplitude = (sigma_f / E) (2N)^b + epsilon_f (2N)^c. N is cycles to failure; 2N is reversals. Strain amplitudes are half ranges. UI strain inputs and plots use percent; epsilon_f is a dimensionless fraction.",
    "Cyclic Ramberg-Osgood converts amplitudes using epsilon_a = sigma_a / E + (sigma_a / K)^(1/n). Mean stress is an independent input; maximum and minimum stresses equal mean stress plus/minus the calculated stress amplitude. Mean strain and hysteresis loops are not inferred.",
    "Morrow subtracts mean stress from sigma_f in the elastic term. Modified Morrow also multiplies the plastic term by ((sigma_f - mean stress) / sigma_f)^(c/b). Both require mean stress below sigma_f.",
    "SWT solves maximum stress times strain amplitude = (sigma_f squared / E)(2N)^(2b) + sigma_f epsilon_f (2N)^(b+c), requiring positive maximum stress. The SWT life curve holds the query maximum stress fixed. Its component curves are equation terms, not physical elastic/plastic strain amplitudes.",
    "At zero mean stress, the uncorrected Coffin-Manson-Basquin equation is used, matching the reliability library convention. Selecting None ignores a nonzero mean stress in life estimation.",
    "Material properties are specified point values. No data are fitted, and no confidence intervals or failure probabilities are implied. Default materials are illustrative, not certified material properties. Use compatible cyclic test properties, units, temperature and environment.",
    "The model predicts the fatigue endpoint associated with the supplied coefficients, commonly crack initiation. It does not predict subsequent crack propagation, structural rupture, creep, mean-stress relaxation, sequence effects or variable-amplitude damage. Supported life inversion is 0.5 to 1e15 cycles.",
]


def finite(value, label, low=None, high=None):
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(label + ": enter a number.") from None
    if (
        not np.isfinite(value)
        or (low is not None and value < low)
        or (high is not None and value > high)
    ):
        raise ValueError(label + ": value is outside the supported range.")
    return value


def properties(settings, p):
    out = {}
    for key in PARAMETERS:
        lo, hi = (
            (-2.0, -1e-4)
            if key in {"b", "c"}
            else (0.001, 1.0)
            if key == "n"
            else (1e-9, 10.0)
            if key == "epsilon_f"
            else (1e-6, 1e12)
        )
        out[key] = finite(settings[p + "_" + key], PARAMETERS[key], lo, hi)
    return out


def strain_components(stress, p):
    stress = np.asarray(stress, dtype=float)
    elastic = stress / p["E"]
    with np.errstate(over="ignore", invalid="ignore"):
        plastic = (stress / p["K"]) ** (1 / p["n"])
    return elastic, plastic


def stress_from_strain(strain, p):
    # Solve on log-stress: the amplitude equation is positive and monotone.
    def residual(logstress):
        a, b = strain_components(10.0**logstress, p)
        return float(np.logaddexp(np.log(a), np.log(b) if b > 0 else -np.inf) - np.log(strain))

    low, high = -30.0, np.log10(p["E"] * strain)
    if residual(low) > 0:
        raise ValueError("Stress amplitude is below the supported numerical range.")
    return float(10.0 ** brentq(residual, low, high, xtol=1e-12))


def equation_terms(p, method, mean, maximum):
    if method == "None" or mean == 0:
        return [p["sigma_f"] / p["E"], p["b"], p["epsilon_f"], p["c"]], "None"
    if method in {"Morrow", "Modified Morrow"}:
        adjusted = p["sigma_f"] - mean
        if adjusted <= 0:
            raise ValueError(
                "Morrow corrections require mean stress below the fatigue strength coefficient."
            )
        plastic = p["epsilon_f"]
        if method == "Modified Morrow":
            with np.errstate(over="ignore", invalid="ignore"):
                plastic *= float(np.exp((p["c"] / p["b"]) * np.log(adjusted / p["sigma_f"])))
        terms = [adjusted / p["E"], p["b"], plastic, p["c"]]
    else:
        if maximum <= 0:
            raise ValueError(
                "SWT requires positive maximum stress; a wholly compressive cycle is unsupported."
            )
        terms = [
            p["sigma_f"] ** 2 / (p["E"] * maximum),
            2 * p["b"],
            p["sigma_f"] * p["epsilon_f"] / maximum,
            p["b"] + p["c"],
        ]
    if not np.isfinite(terms).all() or terms[0] <= 0 or terms[2] <= 0:
        raise ValueError("The correction produces coefficients outside the numerical range.")
    return terms, method


def components(terms, cycles):
    a, b, c, d = terms
    reversals = 2 * np.asarray(cycles, dtype=float)
    return a * reversals**b, c * reversals**d


def solve_life(terms, strain):
    a, b, c, d = terms

    def residual(logcycles):
        logrev = np.log(2) + logcycles * np.log(10)
        return float(np.logaddexp(np.log(a) + b * logrev, np.log(c) + d * logrev) - np.log(strain))

    low, high = np.log10(0.5), 15.0
    if residual(low) < 0:
        raise ValueError(
            "Predicted life is below 0.5 cycles. Review loading and material properties."
        )
    if residual(high) > 0:
        raise ValueError(
            "Predicted life exceeds 1e15 cycles; no finite supported estimate is available."
        )
    return float(10.0 ** brentq(residual, low, high, xtol=1e-12))


@dataclass
class StrainLifeResult:
    designs: list
    comparison: pd.DataFrame
    parameters: pd.DataFrame
    notices: list
    unit: str
    correction: str
    input_mode: str
    workspace: str = "physics_strain"


def calculate(settings):
    if settings["unit"] not in ["MPa", "GPa", "Pa", "psi", "ksi"]:
        raise ValueError("Choose a supported stress unit.")
    method = settings["correction"]
    mode = settings["input_mode"]
    if method not in METHODS:
        raise ValueError("Choose a supported mean-stress correction.")
    if mode not in ["Strain amplitude", "Stress amplitude"]:
        raise ValueError("Choose strain or stress amplitude.")
    mean = finite(settings["strain_mean_stress"], "Mean stress", -1e12, 1e12)
    strain = (
        finite(settings["strain_percent"], "Strain amplitude (%)", 1e-7, 100.0) / 100
        if mode == "Strain amplitude"
        else None
    )
    stress = (
        finite(settings["stress_amplitude"], "Stress amplitude", 1e-9, 1e12)
        if mode == "Stress amplitude"
        else None
    )
    designs = []
    rows = []
    parameter_rows = []
    notices = []
    for prefix, label in [("a", "Design A")] + (
        [("b", "Design B")] if settings["compare_enabled"] else []
    ):
        p = properties(settings, prefix)
        name = str(settings[prefix + "_name"]).strip() or label
        sa = stress_from_strain(strain, p) if strain is not None else stress
        elastic, plastic = (float(x) for x in strain_components(sa, p))
        ea = strain if strain is not None else elastic + plastic
        if not np.isfinite(ea) or not 0 < ea <= 1:
            raise ValueError(label + ": cyclic strain exceeds the supported range of 0–100%.")
        maximum = mean + sa
        minimum = mean - sa
        terms, effective = equation_terms(p, method, mean, maximum)
        life = solve_life(terms, ea)
        first, second = (float(x) for x in components(terms, life))
        # Equal contributions may not exist or may be outside the supported domain.
        transition = None
        if abs(terms[1] - terms[3]) > 1e-12:
            logn = (np.log(terms[2]) - np.log(terms[0])) / (terms[1] - terms[3]) - np.log(2)
            if np.log(0.5) <= logn <= np.log(1e15):
                transition = float(np.exp(logn))
        designs.append(
            {
                "label": label,
                "name": name,
                "properties": p,
                "strain": ea,
                "stress": sa,
                "mean": mean,
                "maximum": maximum,
                "minimum": minimum,
                "elastic_strain": elastic,
                "plastic_strain": plastic,
                "life": life,
                "terms": terms,
                "effective": effective,
                "term1": first,
                "term2": second,
                "transition": transition,
            }
        )
        rows.append(
            {
                "Design": label,
                "Material": name,
                "Life (cycles)": life,
                "Reversals": 2 * life,
                "Strain amplitude (%)": ea * 100,
                "Stress amplitude": sa,
                "Elastic strain (%)": elastic * 100,
                "Plastic strain (%)": plastic * 100,
                "Mean stress": mean,
                "Maximum stress": maximum,
                "Minimum stress": minimum,
                "Applied correction": effective,
            }
        )
        parameter_rows.extend(
            {"Design": label, "Property": PARAMETERS[k], "Value": v} for k, v in p.items()
        )
        if life < 10:
            notices.append(
                label
                + ": fewer than 10 cycles predicted; verify material applicability in this regime."
            )
    if mean == 0 and method != "None":
        notices.append(
            "Zero mean stress: using uncorrected Coffin–Manson, following the library convention."
        )
    if mean != 0 and method == "None":
        notices.append(
            "Mean stress is nonzero; the selected uncorrected model ignores its effect on life."
        )
    if any(d["effective"] == "SWT" for d in designs):
        notices.append(
            "SWT curves hold each design’s query maximum stress fixed; component curves are SWT equation terms."
        )
    return StrainLifeResult(
        designs,
        pd.DataFrame(rows),
        pd.DataFrame(parameter_rows),
        notices,
        settings["unit"],
        method,
        mode,
    )


def chart(
    result,
    selected="Design A",
    plot_view="Strain–life curve",
    show_comparison=True,
    show_components=True,
):
    designs = (
        result.designs if show_comparison else [d for d in result.designs if d["label"] == selected]
    )
    fig = go.Figure()
    colors = {"Design A": "#276b9a", "Design B": "#be7539"}
    ys = []
    if plot_view == "Strain–life curve":
        xmin = max(np.log10(0.5), min(np.log10(d["life"]) for d in designs) - 2)
        xmax = min(15, max(np.log10(d["life"]) for d in designs) + 2)
        x = np.logspace(xmin, xmax, 350)
        for d in designs:
            color = colors[d["label"]]
            a, b = components(d["terms"], x)
            name = d["label"] + " · " + d["name"]
            if show_components:
                for y, title, dash in [
                    (a, "SWT elastic term" if d["effective"] == "SWT" else "Elastic term", "dash"),
                    (b, "SWT mixed term" if d["effective"] == "SWT" else "Plastic term", "dot"),
                ]:
                    fig.add_trace(
                        go.Scatter(
                            x=x,
                            y=y * 100,
                            mode="lines",
                            line=dict(color=color, dash=dash),
                            name=d["label"] + " · " + title,
                        )
                    )
                    ys.extend(y * 100)
            fig.add_trace(
                go.Scatter(x=x, y=(a + b) * 100, mode="lines", line_color=color, name=name)
            )
            ys.extend((a + b) * 100)
            fig.add_trace(
                go.Scatter(
                    x=np.array([d["life"]]),
                    y=np.array([d["strain"] * 100]),
                    mode="markers",
                    marker=dict(color=color, size=10, symbol="diamond"),
                    name=d["label"] + " · Query",
                )
            )
        fig.update_layout(
            xaxis=dict(title="Life N (cycles)", type="log", range=[xmin, xmax]),
            yaxis=dict(
                title="Strain amplitude (%)",
                type="log",
                range=[np.log10(min(ys)) - 0.1, np.log10(max(ys)) + 0.1],
            ),
        )
    else:
        largest = max(d["strain"] for d in designs) * 1.3
        xmax = largest * 100
        for d in designs:
            p = d["properties"]
            top = stress_from_strain(largest, p)
            stress = np.linspace(0, top, 350)
            a, b = strain_components(stress, p)
            color = colors[d["label"]]
            if show_components:
                for x, title, dash in [(a, "Elastic strain", "dash"), (b, "Plastic strain", "dot")]:
                    fig.add_trace(
                        go.Scatter(
                            x=x * 100,
                            y=stress,
                            mode="lines",
                            line=dict(color=color, dash=dash),
                            name=d["label"] + " · " + title,
                        )
                    )
            fig.add_trace(
                go.Scatter(
                    x=(a + b) * 100,
                    y=stress,
                    mode="lines",
                    line_color=color,
                    name=d["label"] + " · " + d["name"],
                )
            )
            ys.extend(stress)
            fig.add_trace(
                go.Scatter(
                    x=np.array([d["strain"] * 100]),
                    y=np.array([d["stress"]]),
                    mode="markers",
                    marker=dict(color=color, size=10, symbol="diamond"),
                    name=d["label"] + " · Query",
                )
            )
        fig.update_layout(
            xaxis=dict(title="Cyclic strain amplitude (%)", range=[0, xmax]),
            yaxis=dict(title=f"Stress amplitude ({result.unit})", range=[0, max(ys) * 1.05]),
        )
    fig.update_layout(
        template="plotly_white",
        height=470,
        margin=dict(l=10, r=15, t=20, b=10),
        legend=dict(orientation="h", y=-0.22),
    )
    return fig


def pack_result(result):
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{
            k: table(getattr(result, k))
            if k in {"comparison", "parameters"}
            else deepcopy(getattr(result, k))
            for k in StrainLifeResult.__dataclass_fields__
        },
    }


def unpack_result(payload):
    from snapshots import restore_table

    return StrainLifeResult(
        **{
            k: restore_table(payload[k])
            if k in {"comparison", "parameters"}
            else deepcopy(payload[k])
            for k in StrainLifeResult.__dataclass_fields__
        }
    )


def report_sections(run):
    from reports import static_chart

    r = unpack_result(run["result"])
    summary = pd.DataFrame(
        [
            ["Method", "Strain-life fatigue"],
            ["Stress unit", r.unit],
            ["Loading input", r.input_mode],
            ["Requested correction", r.correction],
            ["Properties", "Specified; point estimates only"],
        ],
        columns=["Measure", "Value"],
    )
    comparison = r.comparison.drop(columns="Material").melt(
        id_vars="Design", var_name="Measure", value_name="Value"
    )
    return (
        summary,
        static_chart(chart(r, **run["view"])),
        [("Design comparison", comparison), ("Material properties", r.parameters)],
        r.notices + NOTES,
    )
