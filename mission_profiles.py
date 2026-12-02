"""Blockwise equivalent exposure and linear cumulative damage for one mechanism."""

import math
from copy import deepcopy

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from strain_life import finite
from stress_units import STRESS_TYPES, convert_stress

SETTINGS = {"mission_enabled": False, "mission_repetitions": 1.0, "mission_profiles": {}}
VIEWS = ["Equivalent exposure by block", "Damage by block"]
NOTES = [
    "A mission profile is one ordered pass through the entered blocks. Each design has its own profile. Block acceleration is life at the selected Use conditions divided by life at the block conditions. Equivalent use exposure is the sum of block exposure times block acceleration; repeated-profile exposure multiplies this sum by the requested repetitions. Fractional repetitions scale every block proportionally, not a chronological partial pass.",
    "With reference life at the selected Test conditions, use-condition life = reference life times use/test AF. Linear damage per block = equivalent use exposure / use-condition life = block exposure / predicted block life. Total damage D is additive. D = 1 is the assumed life endpoint, not a failure probability or qualification confidence.",
    "Repetitions to D = 1 is the continuous damage-equivalent value 1/Dprofile. Life to D = 1 starts undamaged and repeats blocks in the entered order, completing whole profiles then the fraction of the final block needed to reach the limit. It is not remaining life after the requested repetitions. Total damage is order independent; the within-profile time to the limit can depend on block order.",
    "For thermal models, exposures and equivalent exposures are cycles. Elapsed hours sum cycles/frequency for each block, including the partial final block for life. These are continuously repeating cycle durations, not calendar life including unspecified idle time. Fractional cycles are model estimates, not whole-cycle test counts.",
    "Only one failure mechanism is accumulated in a profile. Assumes linear, independent damage increments and compatible reference endpoints; no recovery, load-history interaction, mechanism changes, transitions between blocks, rainflow counting or coupled time/cycle damage is inferred. Static-stress blocks are constant conditions; thermal blocks are full repeating cycles. Defaults are illustrative.",
    "Linear accumulation follows the Palmgren-Miner hypothesis: https://reliability.readthedocs.io/en/stable/Palmgren-Miner%20linear%20damage%20model.html. Extending acceleration laws to variable conditions uses this additional assumption. A statistical reference life does not turn the resulting damage index into a probability.",
]


def context(s):
    from eyring_models import FORMS, stress_info
    from mechanism_models import EYRING_MODEL, THERMAL_MODELS

    model = s["mechanism"]
    thermal = model in THERMAL_MODELS
    unit = s["thermal_temp_unit"] if thermal else s["temp_unit"]
    bank = model
    kind = None
    stress_unit = None
    canonical = None
    name = "Stress"
    if model == "Hallberg–Peck":
        kind = "Humidity"
        stress_unit = canonical = "%RH"
        name = "Humidity"
    elif model == "Black’s equation":
        kind = "Current density"
        stress_unit = s["density_unit"]
        canonical = "A/cm²"
        name = kind
    elif model == EYRING_MODEL:
        bank += "|" + s["eyring_form"]
        if s["eyring_form"] != FORMS[0]:
            kind, _, stress_unit, name, _ = stress_info(s)
            canonical = STRESS_TYPES[kind][0]
            bank += "|" + kind
    columns = (
        ["Block", "Exposure"]
        + (["Minimum", "Maximum", "Frequency"] if thermal else ["Temperature"])
        + (["Stress"] if kind else [])
    )
    return dict(
        bank=bank,
        thermal=thermal,
        temp_unit=unit,
        kind=kind,
        stress_unit=stress_unit,
        canonical=canonical,
        name=name,
        columns=columns,
        unit="cycles" if thermal else s["unit"],
    )


def example(s, prefix):
    c = context(s)
    b = prefix == "b"
    if c["thermal"]:
        return [
            {
                "Block": "Mild",
                "Exposure": 80.0 if not b else 60.0,
                "Minimum": 293.15,
                "Maximum": 333.15,
                "Frequency": 1.0,
            },
            {
                "Block": "Severe",
                "Exposure": 20.0 if not b else 30.0,
                "Minimum": 253.15,
                "Maximum": 373.15,
                "Frequency": 2.0,
            },
        ]
    rows = [
        {"Block": "Standby", "Exposure": 16.0 if not b else 18.0, "Temperature": 298.15},
        {
            "Block": "Operating",
            "Exposure": 8.0 if not b else 6.0,
            "Temperature": 333.15 if not b else 328.15,
        },
    ]
    if c["kind"]:
        from eyring_models import STRESSES

        if c["kind"] == "Humidity":
            values = [60.0, 85.0]
        elif c["kind"] == "Current density":
            values = [2e5, 1e6]
        else:
            values = STRESSES[c["kind"]][1:3]
        for row, value in zip(rows, values, strict=False):
            row["Stress"] = value
    return rows


def get_rows(s, prefix):
    c = context(s)
    return deepcopy(
        s.get("mission_profiles", {}).get(c["bank"], {}).get(prefix, example(s, prefix))
    )


def display_frame(s, rows, to_display=True):
    """Canonical K/stress units in storage; editor and CSV use current display units."""
    c = context(s)
    f = pd.DataFrame(rows, columns=c["columns"])
    temperatures = ["Minimum", "Maximum"] if c["thermal"] else ["Temperature"]
    for key in temperatures:
        values = pd.to_numeric(f[key], errors="coerce")
        f[key] = convert_stress(
            values, "K" if to_display else c["temp_unit"], c["temp_unit"] if to_display else "K"
        )
    if c["kind"]:
        values = pd.to_numeric(f["Stress"], errors="coerce")
        f["Stress"] = convert_stress(
            values,
            c["canonical"] if to_display else c["stress_unit"],
            c["stress_unit"] if to_display else c["canonical"],
        )
    return f


def block_log_af(s, p, row):
    from mechanism_models import EYRING_MODEL, log_acceleration

    c = context(s)
    if c["thermal"]:
        from thermal_cycling import log_af

        lo = finite(row["Minimum"], "Minimum temperature (K)", 1e-12, 1e6)
        hi = finite(row["Maximum"], "Maximum temperature (K)", 1e-12, 1e6)
        if hi <= lo:
            raise ValueError("Maximum temperature must exceed minimum.")
        frequency = finite(row["Frequency"], "Frequency", 1e-9, 1e9)
        q = {**p, "test_min_k": lo, "test_range_k": hi - lo, "test_frequency": frequency}
        return float(log_af(q))
    t = finite(row["Temperature"], "Temperature (K)", 1e-12, 1e6)
    stress = 1.0
    if c["kind"]:
        stress = finite(row["Stress"], c["name"], 1e-12, 100.0 if c["kind"] == "Humidity" else 1e15)
        stress = float(convert_stress(stress, c["canonical"], c["stress_unit"]))
    if s["mechanism"] == EYRING_MODEL:
        from eyring_models import log_af

        return float(log_af(p, test_k=t, test_stress=stress))
    return float(
        log_acceleration(s["mechanism"], p["ea"], p["n"], p["use_k"], t, p["use_stress"], stress)
    )


def positive(value, label):
    if not np.isfinite(value) or value < 1e-300 or value > 1e300:
        raise ValueError(label + " is outside the supported numerical range.")
    return float(value)


def limit_exposure(exposures, damages, hours=None):
    """Exact first threshold crossing for ordered repetitions, without iteration over profiles."""
    total = math.fsum(damages)
    full = math.floor(1.0 / total)
    remaining = max(0.0, 1.0 - full * total)
    positive(math.fsum(exposures) / total, "Life estimate")  # numerical range guard
    life = full * math.fsum(exposures)
    elapsed = full * math.fsum(hours) if hours else None
    for i, damage in enumerate(damages):
        if remaining <= 1e-14:
            break
        fraction = min(1.0, remaining / damage) if damage > 0 else 1.0
        life += exposures[i] * fraction
        if hours:
            elapsed += hours[i] * fraction
        remaining = max(0.0, remaining - damage)
    return positive(life, "Life estimate"), positive(
        elapsed, "Elapsed life estimate"
    ) if hours else None


def calculate(s, r):
    from mechanism_models import checked_exp

    c = context(s)
    repeats = finite(s["mission_repetitions"], "Profile repetitions", 1e-12, 1e12)
    output = {"unit": r.unit, "thermal": c["thermal"], "repetitions": repeats, "designs": []}
    for design in r.designs:
        prefix = "a" if design["label"] == "Design A" else "b"
        raw = get_rows(s, prefix)
        try:
            if not raw:
                raise ValueError("Enter at least one mission block.")
            if len(raw) > 500:
                raise ValueError("Use at most 500 mission blocks.")
            rows = []
            exposures = []
            equivalents = []
            hours = []
            damages = []
            for i, row in enumerate(raw):
                try:
                    n = finite(row.get("Exposure"), "Block exposure", 0.0, 1e15)
                    logaf = block_log_af(s, design["conditions"], row)
                    af = checked_exp(logaf, "Block acceleration factor")
                    eq = checked_exp(np.log(n) + logaf, "Block equivalent exposure") if n else 0.0
                    item = {
                        "Block": str(row.get("Block") or "Block " + str(i + 1))[:100],
                        "Exposure": n,
                        "AF to use": af,
                        "Equivalent use exposure": eq,
                    }
                    if c["thermal"]:
                        duration = n / float(row["Frequency"])
                        hours.append(duration)
                        item["Elapsed hours"] = duration
                    if design["projected"] is not None:
                        damage = (
                            checked_exp(np.log(eq) - np.log(design["projected"]), "Block damage")
                            if eq
                            else 0.0
                        )
                        damages.append(damage)
                        item["Damage"] = damage
                    rows.append(item)
                    exposures.append(n)
                    equivalents.append(eq)
                except (ValueError, KeyError, TypeError) as exc:
                    raise ValueError("Block " + str(i + 1) + ": " + str(exc)) from None
            exposure = positive(math.fsum(exposures), "Profile exposure")
            equivalent = positive(math.fsum(equivalents), "Profile equivalent exposure")
            cumulative = 0.0
            for item in rows:
                item["Contribution (%)"] = item["Equivalent use exposure"] / equivalent * 100.0
                if damages:
                    cumulative += item["Damage"]
                    item["Cumulative damage"] = cumulative
            result = {
                "label": design["label"],
                "name": design["name"],
                "rows": rows,
                "inputs": display_frame(s, raw).to_dict(orient="records"),
                "input_units": {
                    "Exposure": c["unit"],
                    "Temperature": c["temp_unit"],
                    "Minimum": c["temp_unit"],
                    "Maximum": c["temp_unit"],
                    "Frequency": "cycles/hour",
                    "Stress": c["stress_unit"],
                },
                "profile_exposure": exposure,
                "profile_equivalent": equivalent,
                "total_exposure": positive(exposure * repeats, "Total exposure"),
                "total_equivalent": positive(equivalent * repeats, "Total equivalent exposure"),
            }
            if c["thermal"]:
                result.update(
                    profile_hours=positive(math.fsum(hours), "Profile hours"),
                    total_hours=positive(math.fsum(hours) * repeats, "Total hours"),
                )
            if damages:
                damage = positive(math.fsum(damages), "Profile damage")
                life, life_hours = limit_exposure(exposures, damages, hours)
                result.update(
                    profile_damage=damage,
                    total_damage=positive(damage * repeats, "Total damage"),
                    repetitions_to_limit=positive(1 / damage, "Repetitions to limit"),
                    life_exposure=life,
                )
                if c["thermal"]:
                    result["life_hours"] = life_hours
            output["designs"].append(result)
        except (ValueError, OverflowError, TypeError) as exc:
            raise ValueError(design["label"] + " mission: " + str(exc)) from None
    return output


def comparison(m):
    rows = []
    for d in m["designs"]:
        row = {
            "Design": d["label"],
            "Name": d["name"],
            "Profile exposure (" + m["unit"] + ")": d["profile_exposure"],
            "Total exposure (" + m["unit"] + ")": d["total_exposure"],
            "Total equivalent use (" + m["unit"] + ")": d["total_equivalent"],
        }
        if m["thermal"]:
            row["Total elapsed hours"] = d["total_hours"]
        if "total_damage" in d:
            row.update(
                {
                    "Damage per profile": d["profile_damage"],
                    "Total damage": d["total_damage"],
                    "Repetitions to D = 1": d["repetitions_to_limit"],
                    "Life to D = 1 (" + m["unit"] + ")": d["life_exposure"],
                }
            )
            if m["thermal"]:
                row["Life to D = 1 (hours)"] = d["life_hours"]
        rows.append(row)
    return pd.DataFrame(rows)


def chart(m, selected="Design A", show_comparison=True, mission_plot=VIEWS[0]):
    damage = mission_plot == VIEWS[1] and all("total_damage" in d for d in m["designs"])
    fig = go.Figure()
    values = []
    selected_designs = [d for d in m["designs"] if show_comparison or d["label"] == selected]
    count = max(len(d["rows"]) for d in selected_designs)
    for index, d in enumerate(selected_designs):
        if not show_comparison and d["label"] != selected:
            continue
        y = [row["Damage" if damage else "Equivalent use exposure"] for row in d["rows"]]
        values.extend(y)
        fig.add_trace(
            go.Bar(
                x=np.arange(1, len(y) + 1) + (index - (len(selected_designs) - 1) / 2) * 0.38,
                y=y,
                width=0.35,
                text=[row["Block"] for row in d["rows"]],
                textposition="none",
                hovertemplate="%{text}<br>%{y:.6g}<extra>%{fullData.name}</extra>",
                name=d["label"] + " · " + d["name"],
                marker_color="#276b9a" if d["label"] == "Design A" else "#be7539",
            )
        )
    fig.update_layout(
        template="plotly_white",
        height=470,
        barmode="group",
        margin=dict(l=10, r=15, t=20, b=10),
        legend=dict(orientation="h", y=-0.25),
        xaxis=dict(
            title="Block in one profile",
            range=[0.5, count + 0.5],
            tickvals=list(range(1, count + 1)),
            ticktext=[str(i) for i in range(1, count + 1)],
        ),
        yaxis=dict(
            title="Damage per profile" if damage else "Equivalent use exposure (" + m["unit"] + ")",
            range=[0, max(values) * 1.1],
        ),
    )
    return fig


def report_tables(m):
    tables = [
        (
            "Mission comparison",
            comparison(m)
            .drop(columns="Name")
            .melt(id_vars="Design", var_name="Measure", value_name="Value"),
        )
    ]
    for d in m["designs"]:
        inputs = pd.DataFrame(d["inputs"]).rename(
            columns={k: k + " (" + u + ")" for k, u in d["input_units"].items() if u}
        )
        # Long format keeps all thermal inputs and result columns readable in PDF.
        tables.extend(
            [
                (
                    d["label"] + " mission inputs",
                    inputs.melt(id_vars="Block", var_name="Input", value_name="Value"),
                ),
                (
                    d["label"] + " block contributions",
                    pd.DataFrame(d["rows"]).melt(
                        id_vars="Block", var_name="Measure", value_name="Value"
                    ),
                ),
            ]
        )
    return tables
