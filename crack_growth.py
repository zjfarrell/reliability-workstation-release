"""Bounded integration of reliability's unnotched thin-plate Paris-law model."""

from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.optimize import brentq

from strain_life import finite

SETTINGS = {"unit": "mm / kN / MPa√m", "compare_enabled": False, "endpoint": "Fracture"}
PARAMETERS = {
    "load": "Maximum load (kN)",
    "width": "Plate width W (mm)",
    "thickness": "Thickness t (mm)",
    "initial": "Initial crack a (mm)",
    "target": "Target crack a (mm)",
    "toughness": "Fracture toughness Kc (MPa√m)",
    "C": "Paris coefficient C",
    "m": "Paris exponent m",
}
for prefix, values in [
    ("a", [100.0, 100.0, 5.0, 1.0, 10.0, 66.0, 6.91e-12, 3.0]),
    ("b", [100.0, 100.0, 6.0, 0.75, 10.0, 70.0, 3.81e-12, 3.0]),
]:
    SETTINGS[prefix + "_name"] = "Plate " + prefix.upper()
    SETTINGS[prefix + "_geometry"] = "Edge"
    SETTINGS.update({prefix + "_" + k: v for k, v in zip(PARAMETERS, values, strict=False)})
VIEW = {
    "selected": "Design A",
    "plot_view": "Crack size vs cycles",
    "show_comparison": True,
    "show_simplified": False,
}
NOTES = [
    "Unnotched thin flat plates with through-thickness edge or centre cracks only. For an edge crack, a is its length; for a centre crack, a is the half-length (total crack length = 2a). Notches, holes and surface cracks are not included.",
    "Constant-amplitude tensile loading from zero to the entered maximum force (R = 0). Force is kN; dimensions are mm; Kc and delta K are MPa sqrt(m). Paris law da/dN = C (delta K)^m uses growth in metres/cycle. C must use those units and match the supplied m; changing m changes the units of C.",
    "Updated geometry follows reliability 0.9.0 fracture_mechanics_crack_growth with D = 0: S = 1000 P / [t (W - a)] in MPa for both crack types. Edge factor = 1.12 - 0.231 x + 10.55 x^2 - 21.72 x^3 + 30.39 x^4; centre factor = sqrt(sec(pi x)), x = a/W. This preserves the library net-section convention, including for centre cracks.",
    "The app integrates dN/da with bounded quadrature and locates delta K = Kc by a root solve. It uses the library growth equations, not its one-cycle Euler loop, so small numerical differences from library cycle counts are expected. At R = 0, delta K equals Kmax.",
    "The simplified comparison holds stress at 1000 P/(t W) and the geometry factor at 1.12 (edge) or 1 (centre). Both curves stop at the first of the requested size, fracture, or the supported geometry boundary a/W = 0.5. A geometry-limit result is not a fracture prediction.",
    "Life starts at the specified existing crack; it excludes crack initiation. Paris-law extrapolation excludes threshold/arrest, closure, overloads, variable loads, plastic collapse and near-fracture acceleration. Check thin-plate and linear-elastic applicability separately; yield strength is not modelled.",
    "Properties are fixed illustrative point values, not certified material data. Curves and endpoint markers are predictions, not observations. No confidence intervals, failure probabilities or safe inspection interval are inferred. Predictions above 1e15 cycles are rejected.",
]
_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(20)


def properties(settings, prefix):
    p = {}
    for key, label in PARAMETERS.items():
        if key == "target" and settings["endpoint"] != "Target crack size":
            continue
        lo, hi = (1e-30, 1.0) if key == "C" else (0.1, 10.0) if key == "m" else (1e-6, 1e6)
        p[key] = finite(settings[prefix + "_" + key], label, lo, hi)
    p["geometry"] = settings[prefix + "_geometry"]
    if p["geometry"] not in {"Edge", "Centre"}:
        raise ValueError("Choose Edge or Centre crack geometry.")
    if p["initial"] >= 0.5 * p["width"]:
        raise ValueError("Initial crack a must be below half the plate width (a/W < 0.5).")
    if "target" in p and not p["initial"] < p["target"] <= 0.5 * p["width"]:
        raise ValueError(
            "Target crack a must exceed the initial crack and be no greater than half the plate width."
        )
    return p


def intensity(a, p, simplified=False):
    a = np.asarray(a, dtype=float)
    x = a / p["width"]
    if simplified:
        factor = 1.12 if p["geometry"] == "Edge" else 1.0
        stress = 1000 * p["load"] / (p["thickness"] * p["width"])
    else:
        factor = (
            1.12 - 0.231 * x + 10.55 * x * x - 21.72 * x**3 + 30.39 * x**4
            if p["geometry"] == "Edge"
            else 1 / np.sqrt(np.cos(np.pi * x))
        )
        stress = 1000 * p["load"] / (p["thickness"] * (p["width"] - a))
    return factor * stress * np.sqrt(np.pi * a / 1000)


def cycles_between(a, b, p, simplified=False):
    """Vectorized Gauss quadrature on log crack length, including m = 2."""
    a, b = np.broadcast_arrays(np.asarray(a, dtype=float), np.asarray(b, dtype=float))
    left, right = np.log(a), np.log(b)
    half = (right - left) / 2
    z = (left + right)[..., None] / 2 + half[..., None] * _NODES
    length = np.exp(z)
    log_inverse = (
        np.log(length) - np.log(1000 * p["C"]) - p["m"] * np.log(intensity(length, p, simplified))
    )
    return half * np.sum(np.exp(log_inverse) * _WEIGHTS, axis=-1)


def prediction(p, simplified=False):
    initial = p["initial"]
    boundary = 0.5 * p["width"]
    # Centre factor is singular at a/W = 0.5; stay inside the domain.
    upper = boundary * (1 - 1e-12) if p["geometry"] == "Centre" and not simplified else boundary
    k_initial = float(intensity(initial, p, simplified))
    already = k_initial >= p["toughness"]
    if already:
        critical = float(
            brentq(
                lambda a: float(intensity(a, p, simplified)) - p["toughness"],
                0.0,
                initial,
                xtol=1e-14,
            )
        )
    elif float(intensity(upper, p, simplified)) >= p["toughness"]:
        critical = float(
            brentq(
                lambda a: float(intensity(a, p, simplified)) - p["toughness"],
                initial,
                upper,
                xtol=1e-12,
            )
        )
    else:
        critical = None
    limit = initial if already else critical if critical is not None else upper
    stop = min(p.get("target", limit), limit)
    status = (
        "Already critical"
        if already
        else "Fracture"
        if critical is not None and stop >= critical
        else "Target reached"
        if "target" in p and stop == p["target"]
        else "Geometry limit"
    )
    # Segment quadrature makes accuracy insensitive to long crack-length spans.
    full = np.geomspace(initial, limit, 401) if limit > initial else np.array([initial])
    if initial < stop < limit:
        full = np.unique(np.append(full, stop))
    counts = np.r_[0.0, np.cumsum(cycles_between(full[:-1], full[1:], p, simplified))]
    if not np.isfinite(counts).all() or counts[-1] > 1e15:
        raise ValueError(
            "Predicted life exceeds the supported range of 1e15 cycles. Review load and Paris coefficients."
        )
    keep = full <= stop
    lengths = full[keep]
    cycles = counts[keep]
    ks = intensity(lengths, p, simplified)
    return {
        "life": float(cycles[-1]),
        "end": float(stop),
        "status": status,
        "critical": critical,
        "fracture_life": float(counts[-1]) if critical is not None else None,
        "initial_intensity": k_initial,
        "cycles": cycles.tolist(),
        "lengths": lengths.tolist(),
        "intensity": ks.tolist(),
        "rate": (1000 * p["C"] * ks ** p["m"]).tolist(),
    }


@dataclass
class CrackGrowthResult:
    designs: list
    comparison: pd.DataFrame
    parameters: pd.DataFrame
    notices: list
    endpoint: str
    unit: str = SETTINGS["unit"]
    workspace: str = "physics_crack"


def calculate(settings):
    if settings["endpoint"] not in {"Fracture", "Target crack size"}:
        raise ValueError("Choose Fracture or Target crack size.")
    designs = []
    rows = []
    inputs = []
    notices = []
    for prefix, label in [("a", "Design A")] + (
        [("b", "Design B")] if settings["compare_enabled"] else []
    ):
        try:
            p = properties(settings, prefix)
            updated = prediction(p)
            simple = prediction(p, True)
        except ValueError as exc:
            raise ValueError(label + ": " + str(exc)) from None
        name = str(settings[prefix + "_name"]).strip() or label
        designs.append(
            {
                "label": label,
                "name": name,
                "properties": p,
                "updated": updated,
                "simplified": simple,
            }
        )
        rows.append(
            {
                "Design": label,
                "Name": name,
                "Stop reason": updated["status"],
                "Cycles to stop": updated["life"],
                "Final a (mm)": updated["end"],
                "Critical a (mm)": updated["critical"],
                "Cycles to fracture": updated["fracture_life"],
                "Initial K (MPa√m)": updated["initial_intensity"],
                "Simplified cycles to stop": simple["life"],
                "Simplified stop reason": simple["status"],
            }
        )
        inputs.extend(
            {
                "Design": label,
                "Property": PARAMETERS.get(k, "Crack geometry"),
                "Value": f"{v:.7g}" if isinstance(v, (int, float)) else v,
            }
            for k, v in p.items()
        )
        if updated["status"] == "Already critical":
            notices.append(
                label
                + ": the initial crack is already at or above Kc; remaining growth life is zero."
            )
        if updated["status"] == "Geometry limit":
            notices.append(
                label
                + ": reached a/W = 0.5 before fracture. Fracture life is unavailable within this model’s geometry range."
            )
        if "target" in p and updated["end"] < p["target"]:
            notices.append(label + ": fracture occurs before the requested crack size.")
        if simple["status"] != updated["status"]:
            notices.append(
                label
                + ": the simplified and updated models stop for different reasons; compare their endpoints as well as cycles."
            )
    return CrackGrowthResult(
        designs, pd.DataFrame(rows), pd.DataFrame(inputs), notices, settings["endpoint"]
    )


def history_frame(result):
    rows = []
    for d in result.designs:
        for key, title in [("updated", "Updated geometry"), ("simplified", "Simplified")]:
            r = d[key]
            rows.extend(
                {
                    "Design": d["label"],
                    "Method": title,
                    "Cycles": n,
                    "Crack a (mm)": a,
                    "Delta K (MPa√m)": k,
                    "Growth (mm/cycle)": rate,
                }
                for n, a, k, rate in zip(
                    r["cycles"], r["lengths"], r["intensity"], r["rate"], strict=False
                )
            )
    return pd.DataFrame(rows)


def chart(
    result,
    selected="Design A",
    plot_view="Crack size vs cycles",
    show_comparison=True,
    show_simplified=False,
):
    designs = (
        result.designs if show_comparison else [d for d in result.designs if d["label"] == selected]
    )
    fig = go.Figure()
    colors = {"Design A": "#276b9a", "Design B": "#be7539"}
    xs = []
    ys = []
    for d in designs:
        for key, _title in [("updated", "Updated geometry")] + (
            [("simplified", "Simplified")] if show_simplified else []
        ):
            r = d[key]
            color = colors[d["label"]]
            if plot_view == "Crack size vs cycles":
                x, y = r["cycles"], r["lengths"]
            elif plot_view == "Stress intensity vs crack size":
                x, y = r["lengths"], r["intensity"]
            else:
                x, y = r["lengths"], r["rate"]
            xs.extend(x)
            ys.extend(y)
            name = d["label"] + " · " + d["name"] + (" · simplified" if key == "simplified" else "")
            fig.add_trace(
                go.Scatter(
                    x=np.asarray(x),
                    y=np.asarray(y),
                    mode="lines",
                    name=name,
                    line=dict(color=color, dash="dash" if key == "simplified" else "solid"),
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=np.asarray([x[0], x[-1]]),
                    y=np.asarray([y[0], y[-1]]),
                    mode="markers",
                    name=d["label"]
                    + " · "
                    + r["status"]
                    + (" (simplified)" if key == "simplified" else ""),
                    marker=dict(color=color, size=8, symbol="diamond"),
                    showlegend=False,
                )
            )
        if plot_view == "Stress intensity vs crack size":
            top = d["properties"]["toughness"]
            x = np.array(
                [
                    d["properties"]["initial"],
                    max(d["updated"]["end"], d["simplified"]["end"] if show_simplified else 0),
                ]
            )
            fig.add_trace(
                go.Scatter(
                    x=x,
                    y=np.array([top, top]),
                    mode="lines",
                    name=d["label"] + " · Kc",
                    line=dict(color=colors[d["label"]], dash="dot"),
                )
            )
            ys.append(top)
    xname = "Cycles from initial crack" if plot_view == "Crack size vs cycles" else "Crack a (mm)"
    yname = {
        "Crack size vs cycles": "Crack a (mm)",
        "Stress intensity vs crack size": "Stress intensity (MPa√m)",
        "Growth rate vs crack size": "Growth rate (mm/cycle)",
    }[plot_view]
    fig.update_layout(
        template="plotly_white",
        height=470,
        margin=dict(l=10, r=15, t=20, b=10),
        legend=dict(orientation="h", y=-0.22),
        xaxis=dict(title=xname, range=[0, max(max(xs) * 1.04, 1e-6)]),
        yaxis=dict(title=yname, range=[0, max(max(ys) * 1.08, 1e-9)]),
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
            for k in CrackGrowthResult.__dataclass_fields__
        },
    }


def unpack_result(payload):
    from snapshots import restore_table

    return CrackGrowthResult(
        **{
            k: restore_table(payload[k])
            if k in {"comparison", "parameters"}
            else deepcopy(payload[k])
            for k in CrackGrowthResult.__dataclass_fields__
        }
    )


def report_sections(run):
    from reports import static_chart

    r = unpack_result(run["result"])
    summary = pd.DataFrame(
        [
            ["Method", "Crack growth · Paris law"],
            ["Loading", "Zero to maximum force (R = 0)"],
            ["Requested endpoint", r.endpoint],
            ["Units", r.unit],
            ["Properties", "Specified; point estimates only"],
        ],
        columns=["Measure", "Value"],
    )
    comparison = r.comparison.drop(columns="Name").melt(
        id_vars="Design", var_name="Measure", value_name="Value"
    )
    return (
        summary,
        static_chart(chart(r, **run["view"])),
        [("Design comparison", comparison), ("Geometry, load and material", r.parameters)],
        r.notices + NOTES,
    )
