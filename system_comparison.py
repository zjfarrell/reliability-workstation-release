"""Reproducible system design comparisons at a common operating age and confidence."""

from copy import deepcopy
from types import SimpleNamespace
from typing import Any

import pandas as pd

import system_reliability as system
from system_uncertainty import reliability_difference

Record = dict[str, Any]
NOTES = [
    "All designs use the same operating life, plot horizon, time unit and confidence level. Pinned part conditions remain specific to each design.",
    "Changes are candidate minus baseline. Reliability changes and their intervals are in percentage points, not relative percent. An interval spanning zero does not resolve the direction of the change at this confidence level.",
    "Difference intervals use a first-order normal approximation and account for fits shared across designs. They are pairwise intervals, not simultaneous comparisons or a probability that a design is best. Overlap of individual design bands is not a test of the difference.",
    "Physical failures remain independent with active redundancy. Repairs, common causes, standby switching and load sharing are not modeled. Part count is not cost or weight.",
]
COLORS = ["#087f72", "#c05a28", "#4264ba", "#923e98"]


def design_inputs(doc: Record, selected: list[str]) -> list[Record]:
    analyses = {a["id"]: a for a in doc["analyses"] if a["workspace"] == "system"}
    owners = {s["analysis_id"]: s for s in doc.get("systems", [])}
    designs = []
    for identity in selected:
        if identity not in analyses:
            raise ValueError("A selected system is no longer available.")
        a = analyses[identity]
        owner = owners.get(identity, {})
        designs.append(
            {
                "id": identity,
                "name": owner.get("name", a["name"]),
                "revision": owner.get("revision", ""),
                "tree": deepcopy(a["settings"]["tree"]),
            }
        )
    return designs


def copy_design(doc: Record, analysis_id: str, name: str) -> Record:
    from organization import create_system
    from projects import identifier

    out = deepcopy(doc)
    original = next(a for a in out["analyses"] if a["id"] == analysis_id)
    if original["workspace"] != "system":
        raise ValueError("Choose a system design to copy.")
    if any(s["name"].casefold() == name.strip().casefold() for s in out.get("systems", [])):
        raise ValueError("Use a different design name.")
    owner = create_system(out, name)
    copied = out["analyses"][-1]
    copied["settings"] = deepcopy(original["settings"])
    copied["view"] = deepcopy(original["view"])
    copied["notes"] = original["notes"]
    nodes = list(system.walk(copied["settings"]["tree"]))
    ids = {node["id"]: identifier() for node in nodes}
    for node in nodes:
        node["id"] = ids[node["id"]]
    copied["settings"]["tree"]["name"] = owner["name"]
    copied["copied_from_analysis"] = analysis_id
    out["active_analysis"] = copied["id"]
    return out


def calculate(designs: list[Record], settings: Record) -> Any:
    ids = [d["id"] for d in designs]
    if not 2 <= len(ids) <= 4 or len(set(ids)) != len(ids):
        raise ValueError("Choose two to four different system designs.")
    baseline = settings["baseline"]
    if baseline not in ids:
        raise ValueError("Choose a baseline from the selected designs.")
    results = []
    for design in designs:
        try:
            result = system.calculate(
                {
                    "tree": design["tree"],
                    "unit": settings["unit"],
                    "confidence": settings["confidence"],
                },
                {"mission": settings["mission"], "horizon": settings["horizon"]},
            )
        except (ValueError, KeyError, OverflowError, ArithmeticError) as exc:
            raise ValueError(f"{design['name']}: {exc}") from exc
        results.append({**deepcopy(design), "result": result})
    reference = next(d for d in results if d["id"] == baseline)
    rows, differences = [], {}
    for design in results:
        r = design["result"]
        b = reference["result"]
        difference = (
            {"status": "baseline", "issues": []}
            if design["id"] == baseline
            else reliability_difference(b.tree, r.tree, r.unit, r.target, r.confidence)
        )
        differences[design["id"]] = difference
        row = {
            "Design": design["name"],
            "Revision": design["revision"],
            "Role": "Baseline" if design["id"] == baseline else "Alternative",
            "Parts": sum(n["kind"] == "part" for n in system.walk(r.tree)),
            "Reliability (%)": r.reliability * 100,
            "Reliability lower (%)": r.uncertainty.get("target_lower", float("nan")) * 100
            if r.uncertainty.get("target_lower") is not None
            else None,
            "Reliability upper (%)": r.uncertainty.get("target_upper", float("nan")) * 100
            if r.uncertainty.get("target_upper") is not None
            else None,
            "Change (pp)": 100 * (r.reliability - b.reliability),
            "Change lower (pp)": 100 * difference["lower"] if "lower" in difference else None,
            "Change upper (pp)": 100 * difference["upper"] if "upper" in difference else None,
            "Failure probability (%)": 100 * (1 - r.reliability),
            "Restricted mean life": r.restricted_mean,
        }
        for fraction, label in [(0.1, "B10"), (0.5, "Median")]:
            q = next(
                (v for v in r.quantiles.to_dict("records") if v["Failed fraction"] == fraction), {}
            )
            row.update(
                {
                    label + " life": q.get("Life"),
                    label + " lower": q.get("Lower life"),
                    label + " upper": q.get("Upper life"),
                }
            )
        rows.append(row)
    return SimpleNamespace(
        workspace="system_comparison",
        designs=results,
        settings=deepcopy(settings),
        unit=settings["unit"],
        confidence=settings["confidence"] / 100,
        comparison=pd.DataFrame(rows),
        differences=differences,
        notices=NOTES.copy(),
    )


def pack_result(r: Any) -> Record:
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        "workspace": "system_comparison",
        "settings": deepcopy(r.settings),
        "unit": r.unit,
        "confidence": r.confidence,
        "comparison": table(r.comparison),
        "differences": deepcopy(r.differences),
        "notices": r.notices.copy(),
        "designs": [
            {
                **deepcopy({k: v for k, v in d.items() if k != "result"}),
                "result": system.pack_result(d["result"]),
            }
            for d in r.designs
        ],
    }


def unpack_result(p: Record) -> Any:
    from snapshots import restore_table

    return SimpleNamespace(
        **{k: deepcopy(v) for k, v in p.items() if k not in {"comparison", "designs"}},
        comparison=restore_table(p["comparison"]),
        designs=[
            {**deepcopy(d), "result": system.unpack_result(d["result"])} for d in p["designs"]
        ],
    )


def curve_data(r: Any) -> pd.DataFrame:
    return pd.concat(
        [
            d["result"].curves.assign(Design=d["name"], Design_ID=d["id"], Unit=r.unit)
            for d in r.designs
        ],
        ignore_index=True,
    )


def chart(r: Any, view: str = "Survival", show_ci: bool = True) -> Any:
    import plotly.graph_objects as go

    fig = go.Figure()
    layout = system.chart(r.designs[0]["result"], view, show_ci).layout
    for d, color in zip(r.designs, COLORS, strict=False):
        one: Any = system.chart(d["result"], view, show_ci)
        for trace in one.data:
            trace.legendgroup = d["id"]
            trace.line.color = color
            if trace.fill == "tonexty":
                trace.fillcolor = (
                    "rgba(" + ",".join(str(int(color[i : i + 2], 16)) for i in (1, 3, 5)) + ",0.10)"
                )
                trace.showlegend = False
            elif trace.line.width == 0:
                trace.showlegend = False
            else:
                trace.name = d["name"] + (
                    " · baseline" if d["id"] == r.settings["baseline"] else ""
                )
                trace.line.dash = "solid" if d["id"] == r.settings["baseline"] else "dash"
                trace.showlegend = True
            fig.add_trace(trace)
    fig.update_layout(layout)
    fig.update_layout(legend={"orientation": "h", "y": 1.18, "x": 0}, height=450)
    return fig


def report_sections(run: Record):
    from reports import static_chart

    r = unpack_result(run["result"])
    baseline = next(d["name"] for d in r.designs if d["id"] == r.settings["baseline"])
    summary = pd.DataFrame(
        [
            ("Baseline", baseline),
            ("Operating life", f"{r.settings['mission']:g} {r.unit}"),
            ("Plot horizon", f"{r.settings['horizon']:g} {r.unit}"),
            ("Confidence", f"{r.confidence:.0%}"),
        ],
        columns=["Measure", "Value"],
    )
    tables = [
        (
            "Reliability comparison",
            r.comparison[
                ["Design", "Reliability (%)", "Reliability lower (%)", "Reliability upper (%)"]
            ],
        ),
        (
            "Change from baseline",
            r.comparison[["Design", "Change (pp)", "Change lower (pp)", "Change upper (pp)"]],
        ),
        (
            "Life and part count",
            r.comparison[["Design", "Parts", "B10 life", "Median life", "Restricted mean life"]],
        ),
    ]
    notices = r.notices.copy()
    sources = []
    for design in r.designs:
        for node in system.walk(design["tree"]):
            if node["kind"] == "part":
                sources.append(
                    {
                        "Design": design["name"],
                        "Instance": node["name"],
                        "Model": node["source"]["model"],
                        "Saved run": node["source"]["run_id"],
                    }
                )
        notices.extend(
            design["name"] + ": " + issue
            for issue in design["result"].uncertainty.get("issues", [])
        )
        notices.extend(
            design["name"] + " difference: " + issue
            for issue in r.differences[design["id"]].get("issues", [])
        )
    tables.append(("Pinned part models", pd.DataFrame(sources)))
    notices.append(
        "All life values are in " + r.unit + "; restricted mean is limited to the plot horizon."
    )
    return (
        summary,
        static_chart(
            chart(r, run["view"].get("plot_view", "Survival"), run["view"].get("show_ci", True))
        ),
        tables,
        notices,
    )
