"""Mission reliability requirements allocated through the existing success tree.

Weights apportion cumulative hazard at one operating age, not a constant failure
rate. Allocation is a design requirement, never evidence of achieved reliability.
"""

import hashlib
import json
import math
from copy import deepcopy
from types import SimpleNamespace
from typing import Any

import pandas as pd

import system_reliability as system
from allocation_methods import METHODS, describe, input_rows, method_notes, score

Record = dict[str, Any]
DEFAULTS = {
    "target": 95.0,
    "mission": 1000.0,
    "unit": "hours",
    "confidence": 90.0,
    "method": "Equal",
    "conditions": "Normal use",
    "criterion": "Operates throughout the specified mission.",
    "rules": {},
}
NOTES = [
    "Allocated values are minimum reliability requirements at the specified operating life, not achieved reliability, fitted distributions, or constant FIT rates.",
    "The calculation preserves series, parallel and K-of-N logic with independent physical failures and active redundancy. It excludes common causes, repairs and load sharing.",
    "A subsystem block or a standby group is allocated as one element; its target is met by its own design (a subsystem can allocate it further within its own System). A deployment item is allocated like a part: its target includes storage and the deployment itself.",
    "Instances of the same Part revision under the same pinned conditions share a requirement. Reusing a part does not create independent statistical evidence.",
    "Part demonstration confidence is 1 − (1 − overall confidence) / number of requirements (Bonferroni). This protects the joint confidence of predeclared valid part bounds without requiring independent test datasets. Physical failure independence is still required for the system reliability calculation.",
    "A test plan is not a completed demonstration. Model-based lower bounds are approximate and conditional on the selected model; they do not establish qualification by themselves. Confirm revision, conditions and failure criteria for the evidence used.",
]


KINDS = {"part": "Part", "subsystem": "Subsystem", "standby": "Standby group"}


def collapse(tree: Record) -> Record:
    """The tree with each subsystem block and standby group as one allocatable element."""
    if tree.get("subsystem"):
        meta = tree["subsystem"]
        return {
            "id": tree["id"],
            "kind": "part",
            "name": tree["name"],
            "part_name": meta["system_name"],
            "part_revision": meta.get("system_revision", ""),
            "subsystem": deepcopy(meta),
            "source": None,
        }
    if tree.get("kind") == "standby":
        return {
            "id": tree["id"],
            "kind": "part",
            "name": tree["name"],
            "part_name": tree["name"],
            "standby": True,
            "source": None,
        }
    if "children" not in tree:
        return deepcopy(tree)
    return {
        **{k: v for k, v in tree.items() if k != "children"},
        "children": [collapse(c) for c in tree["children"]],
    }


def element_kind(node: Record) -> str:
    return "subsystem" if node.get("subsystem") else "standby" if node.get("standby") else "part"


def groups(tree: Record) -> list[Record]:
    """Group exchangeable installed part requirements; separate ALT use conditions.

    Instances of one System share a requirement, like instances of one Part revision. A
    standby group is its own requirement.
    """
    checked = deepcopy(tree)
    for node in system.walk(checked):
        if node.get("kind") == "part":
            node["source"] = node.get("source") or {"allocation_only": True}
    system.validate(checked)
    result: dict[str, Record] = {}
    for node in system.walk(tree):
        if node["kind"] != "part":
            continue
        src = node.get("source") or {}
        condition: Record = {}
        if src.get("kind") == "alt":
            from alt import DUAL_MODELS

            for suffix in ["", "2"] if src["model"] in DUAL_MODELS else [""]:
                for field in ("stress_type", "stress_name", "stress_unit", "stress_custom_unit"):
                    condition[field + suffix] = src["settings"].get(field + suffix)
                condition["use_stress" + suffix] = src["view"]["use_stress" + suffix]
        kind = element_kind(node)
        identity = (
            {"system": node["subsystem"]["system_id"], "revision": node.get("part_revision", "")}
            if kind == "subsystem"
            else {"standby": node["id"]}
            if kind == "standby"
            else {
                "part": node.get("part_id") or "instance:" + node["id"],
                "revision": node.get("part_revision", ""),
                "conditions": condition,
            }
        )
        key = hashlib.sha256(
            json.dumps(identity, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()
        if key not in result:
            labels = [
                f"{condition.get('stress_name' + suffix) or 'Stress' + suffix}: {condition['use_stress' + suffix]:g} {condition.get('stress_unit' + suffix, '')}"
                for suffix in ("", "2")
                if "use_stress" + suffix in condition
            ]
            result[key] = {
                "id": key,
                "kind": kind,
                **({"system_id": node["subsystem"]["system_id"]} if kind == "subsystem" else {}),
                "part_id": node.get("part_id"),
                "part": node.get("part_name") or node["name"],
                "revision": node.get("part_revision", ""),
                "node_ids": [],
                "instances": [],
                "conditions": condition,
                "condition_label": "; ".join(labels) or "System conditions",
            }
        result[key]["node_ids"].append(node["id"])
        result[key]["instances"].append(node["name"])
    return list(result.values())


def rollup(tree: Record, values: dict[str, float], trail: list[Record] | None = None) -> float:
    """Exact coherent success probability for independent installed instances."""
    if tree["kind"] == "part":
        value = values[tree["id"]]
    else:
        children = [rollup(n, values, trail) for n in tree["children"]]
        if tree["kind"] == "series":
            value = math.prod(children)
        elif tree["kind"] == "parallel":
            value = 1 - math.prod(1 - p for p in children)
        else:
            coefficients = [1.0]
            for p in children:
                updated = [0.0] * (len(coefficients) + 1)
                for i, probability in enumerate(coefficients):
                    updated[i] += probability * (1 - p)
                    updated[i + 1] += probability * p
                coefficients = updated
            value = min(1.0, max(0.0, sum(coefficients[tree["k"] :])))
    if trail is not None:
        trail.append(
            {
                "Block": tree["name"],
                "Rule": system.gate(tree),
                "Required reliability (%)": 100 * value,
            }
        )
    return value


def calculate(tree: Record, settings: Record) -> Any:
    tree = collapse(tree)
    requirements = groups(tree)
    target = float(settings["target"]) / 100
    confidence = float(settings["confidence"]) / 100
    mission = float(settings["mission"])
    if not math.isfinite(target) or not 0 < target < 1:
        raise ValueError("System target must be greater than 0% and less than 100%.")
    if not math.isfinite(confidence) or not 0.5 <= confidence < 1:
        raise ValueError("Overall demonstration confidence must be at least 50% and below 100%.")
    if not math.isfinite(mission) or mission <= 0:
        raise ValueError("Operating life must be positive and finite.")
    if settings["unit"] not in {"hours", "days", "months", "years", "cycles"}:
        raise ValueError("Choose hours, days, months, years or cycles.")
    method = settings["method"]
    if method not in {*METHODS, "Weighted"}:
        raise ValueError("Choose Equal, ARINC or FOO allocation.")
    if not settings["conditions"].strip() or not settings["criterion"].strip():
        raise ValueError("Enter the operating conditions and part pass criterion.")
    from mission_workspace import time_factor

    for node in system.walk(tree):
        if node["kind"] == "part" and node.get("source"):
            time_factor(settings["unit"], node["source"]["unit"])
    rules = settings.get("rules", {})
    if set(rules) - {g["id"] for g in requirements}:
        raise ValueError("Allocation rules reference removed parts. Review the current diagram.")
    for g in requirements:
        rule = rules.get(g["id"], {})
        fixed = rule.get("fixed")
        if fixed is not None and (not math.isfinite(float(fixed)) or not 0 < float(fixed) < 100):
            raise ValueError("Fixed targets must be strictly between 0% and 100%.")
        weight = score(method, rule, g["part"]) if fixed is None else 1.0
        g.update(weight=weight, fixed=None if fixed is None else float(fixed) / 100)
    free = [g for g in requirements if g["fixed"] is None]
    denominator = math.fsum(len(g["node_ids"]) * g["weight"] for g in free)
    for g in requirements:
        g["normalized_weight"] = g["weight"] / denominator if g["fixed"] is None else None
    detail = describe(tree, method, any(g["fixed"] is not None for g in requirements))

    def probabilities(scale: float, endpoint: float | None = None) -> dict[str, float]:
        return {
            n: g["fixed"]
            if g["fixed"] is not None
            else endpoint
            if endpoint is not None
            else math.exp(-g["weight"] * scale)
            for g in requirements
            for n in g["node_ids"]
        }

    if not free:
        scale = 0.0
        if rollup(tree, probabilities(scale)) < target:
            raise ValueError("The fixed part targets do not meet the system target.")
    else:
        maximum = rollup(tree, probabilities(0))
        minimum = rollup(tree, probabilities(0, 0))
        if maximum <= target:
            raise ValueError(
                "The fixed targets make this system target infeasible without perfect remaining parts. Raise fixed targets or lower the system target."
            )
        if minimum >= target:
            raise ValueError(
                "Fixed targets already meet the system goal without the remaining parts. Set their targets explicitly rather than assigning zero reliability."
            )
        lo, hi = 0.0, 1.0
        while rollup(tree, probabilities(hi)) > target:
            hi *= 2
        # Retain the feasible side so roundoff never undershoots the system goal.
        for _ in range(160):
            mid = (lo + hi) / 2
            if mid in {lo, hi}:
                break
            if rollup(tree, probabilities(mid)) >= target:
                lo = mid
            else:
                hi = mid
        scale = lo
    values = probabilities(scale)
    part_confidence = 1 - (1 - confidence) / len(requirements)
    if part_confidence >= 1:
        raise ValueError("The requested confidence exceeds numerical resolution.")
    for g in requirements:
        allocated = values[g["node_ids"][0]]
        if not 0 < allocated < 1:
            raise ValueError(
                "An allocated part target is numerically zero or perfect. Reduce the weight range or revise the system target."
            )
        g.update(reliability=allocated, confidence=part_confidence)
    trail: list[Record] = []
    achieved = rollup(tree, values, trail)
    rows = [
        {
            "Part": g["part"],
            "Type": KINDS[g.get("kind", "part")],
            "Revision": g["revision"],
            "Instances": ", ".join(g["instances"]),
            "Conditions": g["condition_label"],
            "Target reliability (%)": g["reliability"] * 100,
            "One-sided confidence (%)": g["confidence"] * 100,
            **(
                {"Weight": g["weight"]}
                if method == "Weighted"
                else {
                    "Weight per instance (%)": 100 * g["normalized_weight"]
                    if g["normalized_weight"] is not None
                    else None
                }
            ),
            "Allocation": "Fixed" if g["fixed"] is not None else settings["method"],
        }
        for g in requirements
    ]
    return SimpleNamespace(
        workspace="system_allocation",
        tree=deepcopy(tree),
        settings=deepcopy(settings),
        groups=requirements,
        reliability=achieved,
        target=target,
        mission=mission,
        unit=settings["unit"],
        confidence=confidence,
        scale=scale,
        comparison=pd.DataFrame(rows),
        trail=pd.DataFrame(trail),
        method_detail=detail,
        method_inputs=pd.DataFrame(input_rows(requirements, rules, method)),
        notices=method_notes(method, detail) + NOTES.copy(),
    )


def pack_result(r: Any) -> Record:
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        **{
            k: deepcopy(v)
            for k, v in vars(r).items()
            if k not in {"comparison", "trail", "method_inputs", "build_provenance"}
        },
        "comparison": table(r.comparison),
        "trail": table(r.trail),
        **({"method_inputs": table(r.method_inputs)} if hasattr(r, "method_inputs") else {}),
    }


def unpack_result(payload: Record) -> Any:
    from snapshots import restore_table

    return SimpleNamespace(
        **{
            k: deepcopy(v)
            for k, v in payload.items()
            if k not in {"comparison", "trail", "method_inputs"}
        },
        comparison=restore_table(payload["comparison"]),
        trail=restore_table(payload["trail"]),
        **(
            {"method_inputs": restore_table(payload["method_inputs"])}
            if "method_inputs" in payload
            else {}
        ),
    )


def chart(r: Any) -> Any:
    import plotly.graph_objects as go

    labels = [
        g["part"]
        + (" · " + g["revision"] if g["revision"] else "")
        + " · "
        + ", ".join(g["instances"])
        for g in r.groups
    ]
    fig = go.Figure(
        go.Bar(
            name="Allocated target",
            x=[100 * g["reliability"] for g in r.groups],
            y=labels,
            orientation="h",
            marker_color="#087f72",
        )
    )
    fig.update_layout(
        template="plotly_white",
        height=max(300, min(800, 38 * len(labels) + 110)),
        xaxis_title="Allocated mission reliability (%)",
        margin=dict(l=10, r=20, t=20, b=20),
    )
    fig.update_xaxes(range=[0, 100])
    fig.update_yaxes(autorange="reversed")
    return fig


def report_sections(run: Record):
    from reports import static_chart

    r = unpack_result(run["result"])
    summary = pd.DataFrame(
        [
            ("System reliability target", f"{r.target:.6%}"),
            ("Allocated system reliability", f"{r.reliability:.6%}"),
            ("Operating life", f"{r.mission:g} {r.unit}"),
            ("Method", getattr(r, "method_detail", {}).get("name", r.settings["method"])),
            *([("Method scope", r.method_detail["scope"])] if hasattr(r, "method_detail") else []),
            *(
                [("Allocation basis / reference", r.settings["basis"])]
                if r.settings.get("basis")
                else []
            ),
            ("Overall demonstration confidence", f"{r.confidence:.6%}"),
            ("Conditions", r.settings["conditions"]),
            ("Part pass criterion", r.settings["criterion"]),
        ],
        columns=["Measure", "Value"],
    )
    return (
        summary,
        static_chart(chart(r)),
        [("Allocated part targets", r.comparison), ("System target roll-up", r.trail)]
        + (
            [("Allocation method inputs", r.method_inputs)]
            if hasattr(r, "method_inputs") and not r.method_inputs.empty
            else []
        ),
        r.notices,
    )
