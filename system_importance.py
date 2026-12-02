"""Importance measures and minimal cut sets for independent, nonrepairable systems.

System reliability is multilinear in each element's survival probability, so the Birnbaum
importance of an element is exactly the system reliability with that element never failing
minus the system reliability with it failed from the start. For a phased mission the same
holds for the whole mission: the element works through every phase, or never works.

Minimal cut sets follow from the success logic alone. Elements are distinct instances, so a
group fails exactly when enough of its members fail, and a cut set is the union of one cut
set from each failed member. Enumeration stops at an order cap that is lowered until the
list fits; a list is complete when no higher-order cut set was dropped.
"""

from itertools import groupby
from typing import Any

import numpy as np
import pandas as pd

MAX_ORDER = 6
MAX_CUT_SETS = 1000
WORK_LIMIT = 50_000
CURVE_ELEMENTS = 5
CURVE_POINTS = 60


class _TooMany(Exception):
    pass


def element_labels(tree):
    """A readable, distinct label for every part: its name, then its group's name or a number."""
    parents, parts = {}, []

    def visit(node, parent):
        if node["kind"] in ("part", "standby"):
            # A standby group is one element; its members are not.
            parents[node["id"]] = parent
            parts.append(node)
            return
        for child in node.get("children", []):
            visit(child, node)

    visit(tree, None)
    labels = {n["id"]: n["name"] for n in parts}
    named: dict[str, list] = {}
    for node in parts:
        named.setdefault(node["name"], []).append(node)
    for name, nodes in named.items():
        if len(nodes) == 1:
            continue
        groups = [parents[n["id"]] for n in nodes]
        names = [g["name"] for g in groups if g is not None and g is not tree]
        distinct = len(names) == len(nodes) and len(set(names)) == len(nodes)
        for i, (node, group) in enumerate(zip(nodes, groups, strict=True), 1):
            labels[node["id"]] = f"{name} ({group['name']})" if distinct else f"{name} {i}"
    return labels


def minimal_cut_sets(tree, cap):
    """Minimal cut sets of at most `cap` elements, and whether any larger one was dropped."""
    dropped = False
    work = 0

    def visit(node) -> list[frozenset[str]]:
        nonlocal dropped, work
        if node.get("required") is False:
            return []
        if node.get("off"):
            return [frozenset()]
        if node["kind"] in ("part", "standby"):
            return [frozenset([node["id"]])]
        children = [visit(c) for c in node["children"]]
        n = len(children)
        k = n if node["kind"] == "series" else 1 if node["kind"] == "parallel" else node["k"]
        # The group fails when more than n - k members fail.
        need = n - k + 1
        if need <= 0:
            return [frozenset()]
        layers: list[list[frozenset[str]]] = [[frozenset()]] + [[] for _ in range(need)]
        for cuts in children:
            for count in range(min(need, n) - 1, -1, -1):
                for base in layers[count]:
                    for cut in cuts:
                        union = base | cut
                        if len(union) > cap:
                            dropped = True
                            continue
                        layers[count + 1].append(union)
                        work += 1
                        if work > WORK_LIMIT:
                            raise _TooMany
        return minimize(layers[need])

    return visit(tree), dropped


def minimize(sets: list[frozenset[str]]) -> list[frozenset[str]]:
    """Remove duplicates and supersets."""
    kept: set[frozenset[str]] = set()
    for candidate in sorted(set(sets), key=len):
        if any(other <= candidate for other in kept if len(other) < len(candidate)):
            continue
        kept.add(candidate)
    return list(kept)


def cut_sets(tree):
    """The minimal cut sets that fit, the order cap used, and whether the list is complete."""
    for cap in range(MAX_ORDER, 0, -1):
        try:
            sets, dropped = minimal_cut_sets(tree, cap)
        except _TooMany:
            continue
        if len(sets) <= MAX_CUT_SETS:
            return sets, cap, not dropped
    return [], 0, False


def cut_set_rows(sets, labels, failure, phase=None):
    """Rows ranked by probability, each the product of its elements' failure probabilities."""
    rows: list[dict[str, Any]] = []
    for cut in sets:
        ids = sorted(cut, key=lambda i: labels[i])
        rows.append(
            {
                **({"Phase": phase} if phase is not None else {}),
                "Order": len(ids),
                "Elements": " + ".join(labels[i] for i in ids) or "Always failed",
                "Element IDs": ",".join(ids),
                "Probability": float(np.prod([failure[i] for i in ids])) if ids else 1.0,
            }
        )
    rows.sort(key=lambda row: (-row["Probability"], row["Order"], row["Elements"]))
    return rows


def importance(elements, labels, curve, grid, target_index, element_reliability):
    """Birnbaum, criticality and improvement potential at the target, and over time.

    `curve(fixed)` is system reliability over `grid` with the elements in `fixed` held working
    (1) or failed (0).
    """
    base = curve({})
    system = float(base[target_index])
    rows, curves = [], {}
    for node in elements:
        key = node["id"]
        up, down = curve({key: 1.0}), curve({key: 0.0})
        birnbaum = np.clip(up - down, 0, 1)
        curves[key] = birnbaum
        r = float(element_reliability[key])
        b = float(birnbaum[target_index])
        rows.append(
            {
                "Element": labels[key],
                "Element ID": key,
                "Element reliability": r,
                "Birnbaum": b,
                "Criticality": b * (1 - r) / (1 - system) if system < 1 else None,
                "Improvement potential": max(float(up[target_index]) - system, 0.0),
            }
        )
    rows.sort(key=lambda row: (-row["Birnbaum"], row["Element"]))
    for rank, row in enumerate(rows, 1):
        row["Rank"] = rank
    top = [row["Element ID"] for row in rows[:CURVE_ELEMENTS] if row["Birnbaum"] > 0]
    curve_rows = [
        {"Time": float(t), "Element": labels[key], "Birnbaum": float(value)}
        for key in top
        for t, value in zip(grid, curves[key], strict=True)
    ]
    return pd.DataFrame(rows), pd.DataFrame(curve_rows)


def _grid(end, extra):
    return np.unique(np.r_[np.linspace(end / CURVE_POINTS, end, CURVE_POINTS), extra])


def attach(result, tree, leaves, target, horizon):
    """Importance and cut sets for a design whose success logic is the same throughout."""
    from system_reliability import elements as leaf_elements
    from system_reliability import evaluate

    elements = leaf_elements(tree)
    labels = element_labels(tree)
    grid = _grid(horizon, [target])
    index = int(np.searchsorted(grid, target))
    values = {n["id"]: leaves[n["id"]](grid) for n in elements}
    shape = grid.shape

    def curve(fixed):
        held = {**values, **{key: (np.full(shape, v), np.zeros(shape)) for key, v in fixed.items()}}
        leaves = {key: (lambda t, v=value: v) for key, value in held.items()}
        return evaluate(tree, grid, leaves)[0]

    reliability = {key: value[0][index] for key, value in values.items()}
    result.importance, result.importance_curves = importance(
        elements, labels, curve, grid, index, reliability
    )
    sets, cap, complete = cut_sets(tree)
    failure = {key: 1 - float(r) for key, r in reliability.items()}
    result.cut_sets = pd.DataFrame(cut_set_rows(sets, labels, failure))
    result.cut_set_summary = _summary(result.cut_sets, cap, complete)


def attach_phased(result, system, mission):
    """Mission importance, and cut sets for each run of phases with the same requirements."""
    from system_mission import logic_signature
    from system_reliability import elements as leaf_elements

    tree = system.logic[0]["tree"]
    elements = leaf_elements(tree)
    labels = element_labels(tree)
    end = float(system.ends[-1])
    grid = _grid(end, system.ends)
    index = len(grid) - 1
    result.importance, result.importance_curves = importance(
        elements,
        labels,
        lambda fixed: system.reliability(grid, fixed=fixed),
        grid,
        index,
        {key: values[-1] for key, values in system.at_ends.items()},
    )
    rows, caps, complete = [], [], True
    phases = list(enumerate(mission["phases"]))
    runs = groupby(phases, key=lambda item: logic_signature(system.logic[item[0]]["tree"]))
    for _, members in runs:
        group = list(members)
        last = group[-1][0]
        sets, cap, whole = cut_sets(system.logic[last]["tree"])
        caps.append(cap)
        complete = complete and whole
        failure = {key: 1 - float(values[last]) for key, values in system.at_ends.items()}
        name = ", ".join(phase["name"] for _, phase in group)
        rows += cut_set_rows(sets, labels, failure, name)
    result.cut_sets = pd.DataFrame(rows)
    result.cut_set_summary = _summary(result.cut_sets, min(caps), complete)


def _summary(table, cap, complete):
    # An element can be a single-point failure in several phases; count it once.
    single = 0 if table.empty else table.loc[table["Order"] == 1, "Element IDs"].nunique()
    return {"order": cap, "complete": complete, "count": len(table), "single_points": int(single)}
