"""Complete system views, allocation methods and pinned design comparison."""

import base64
import json
from copy import deepcopy
from functools import lru_cache
from io import BytesIO
from math import isfinite
from typing import Any

import pandas as pd

import allocation_methods
import system_allocation as allocation
import system_comparison as comparison
import system_reliability as system
from snapshots import pack, table


@lru_cache(maxsize=128)
def equation_image(equation):
    from matplotlib.mathtext import math_to_image

    buffer = BytesIO()
    math_to_image("$" + equation + "$", buffer, format="svg", dpi=120, color="#17332e")
    return "data:image/svg+xml;base64," + base64.b64encode(buffer.getvalue()).decode()


def configuration(kind) -> dict[str, Any]:
    values = (
        {**deepcopy(allocation.DEFAULTS), "basis": ""}
        if kind == "system_allocation"
        else {
            "unit": "hours",
            "confidence": 95,
            "mission": 1000.0,
            "horizon": 3000.0,
            "plot_view": "Survival",
            "show_ci": True,
            "baseline": "",
        }
        if kind == "system_comparison"
        else {**{k: v for k, v in system.SETTINGS.items() if k != "tree"}, **system.VIEW}
    )
    return {
        "values": values,
        "plots": list(system.VIEWS)
        if kind == "system"
        else ["Survival", "Failure probability (CDF)"],
        "methods": allocation_methods.METHODS,
        "grades": allocation_methods.GRADES,
    }


def context(request):
    from integration_tools import resolved_tree

    tree = resolved_tree(
        request["dependencies"].get("tree"),
        {r["id"]: r for r in request.get("sources", [])},
        request["parts"],
        request.get("systems", []),
        request.get("owner_id"),
        profiles=request.get("profiles", []),
    )
    return {"groups": allocation.groups(allocation.collapse(tree))}


def diagram(request):
    from integration_tools import resolved_tree
    from system_canvas import svg

    mode = request.get("mode", "RBD")
    if mode not in {"RBD", "Fault tree"}:
        raise ValueError("Choose a reliability block diagram or fault tree.")
    tree = resolved_tree(
        request["dependencies"].get("tree"),
        {r["id"]: r for r in request.get("sources", [])},
        request["parts"],
        request.get("systems", []),
        request.get("owner_id"),
        profiles=request.get("profiles", []),
    )
    nodes = list(system.walk(tree))
    if any(n["kind"] not in {"part", "series", "parallel", "koon", "standby"} for n in nodes):
        raise ValueError("Choose supported block connections.")
    values = {}
    calculations = []
    uncertainty = {}
    run = request.get("run")
    if run and run.get("workspace") == "system" and run["settings"]["tree"] == tree:
        from mission_workspace import time_factor
        from system_uncertainty import NOTES

        result = system.unpack_result(run["result"])
        table = run["result"]["comparison"]
        index = table["columns"].index("Reliability")
        # Standby members have no reliability of their own; their group does.
        values = {
            node["id"]: row[index]
            for node, row in zip(nodes, table["data"], strict=True)
            if row[index] is not None
        }
        for node, row in zip(nodes, table["data"], strict=True):
            entry: dict[str, Any] = {
                "id": node["id"],
                "name": node["name"],
                "equation": row[table["columns"].index("Equation")],
                "substitution": system.substitution(node, result),
            }
            if node["kind"] == "part" and node.get("source"):
                source = node["source"]
                dist = system.distribution(source)
                entry.update(
                    model_equation=system.part_equation(source),
                    parameters={
                        key: float(getattr(dist, key))
                        for key in [
                            "alpha",
                            "beta",
                            "mu",
                            "sigma",
                            "Lambda",
                            "gamma",
                            "alpha_1",
                            "beta_1",
                            "alpha_2",
                            "beta_2",
                            "proportion_1",
                        ]
                        if hasattr(dist, key)
                    },
                    source=source["analysis_name"] + " · " + source["run_id"],
                    exposure=f"{result.target:g} {result.unit} = "
                    f"{result.target * time_factor(result.unit, source['unit']):g} {source['unit']}",
                )
                if source["kind"] == "alt":
                    entry["acceleration_equations"] = system.alt_equations(source)
                    entry["conditions"] = {
                        source["settings"].get("stress_name" + suffix, "Stress")
                        + " ("
                        + source["settings"]["stress_unit" + suffix]
                        + ")": source["view"]["use_stress" + suffix]
                        for suffix in (["", "2"] if "use_stress2" in source["view"] else [""])
                    }
            calculations.append(entry)
        selected = next(
            (c for c in calculations if c["id"] == request.get("selected")), calculations[0]
        )
        selected["equation_images"] = [
            equation_image(eq)
            for eq in [
                selected["equation"],
                selected.get("model_equation"),
                *selected.get("acceleration_equations", []),
            ]
            if eq
        ]
        uncertainty = {**run["result"].get("uncertainty", {"status": "legacy"}), "notes": NOTES}
    return {
        "svg": svg(tree, mode, request.get("selected"), values),
        "has_values": bool(values),
        "calculations": calculations,
        "uncertainty": uncertainty,
    }


def evaluate(request):
    from integration_tools import resolved_tree

    kind = request["tool"]
    defaults = configuration(kind)["values"]
    supplied = request.get("settings", {})
    if not isinstance(supplied, dict) or set(supplied) - set(defaults):
        raise ValueError("Unsupported system settings.")
    s = {**deepcopy(defaults), **deepcopy(supplied)}
    for key, default in defaults.items():
        value = s[key]
        if isinstance(default, bool) and type(value) is not bool:
            raise ValueError(f"{key}: choose on or off.")
        if isinstance(default, (int, float)) and not isinstance(default, bool):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not isfinite(value)
            ):
                raise ValueError(f"{key}: enter a finite number.")
        if isinstance(default, str) and (not isinstance(value, str) or len(value) > 2000):
            raise ValueError(f"{key}: enter supported text.")
    if s["unit"] not in ["hours", "days", "months", "years", "cycles", "minutes", "seconds"]:
        raise ValueError("Choose a supported operating-life unit.")
    deps = request.get("dependencies", {})
    sources = {r["id"]: r for r in request.get("sources", [])}
    if kind == "system_comparison":
        if (
            not isinstance(deps, dict)
            or set(deps) != {"designs"}
            or not isinstance(deps["designs"], list)
        ):
            raise ValueError("Choose saved system designs.")
        designs = []
        for rid in deps["designs"]:
            run = sources.get(rid)
            if not run or run.get("workspace") != "system":
                raise ValueError("Choose saved system reliability designs.")
            designs.append(
                {
                    "id": rid,
                    "name": run["analysis_name"],
                    "revision": str(run["input_revision"]),
                    "tree": deepcopy(run["settings"]["tree"]),
                }
            )
        s["baseline"] = s["baseline"] or (deps["designs"][0] if deps["designs"] else "")
        result = comparison.calculate(designs, s)
        module = comparison
        figure = comparison.chart(result, s["plot_view"], s["show_ci"])
    else:
        # A System's own allocation or prediction may carry a target allocated to it from above.
        allowed = {"tree", "mission", "allocation"} if kind == "system" else {"tree", "allocation"}
        if not isinstance(deps, dict) or "tree" not in deps or set(deps) - allowed:
            raise ValueError("Build an installed-part diagram.")
        tree = resolved_tree(
            deps["tree"],
            sources,
            request["parts"],
            request.get("systems", []),
            request.get("owner", {}).get("id"),
            request.get("subsystem_latest"),
            request.get("profiles", []),
        )
        s["tree"] = tree
        if deps.get("mission") is not None:
            from system_mission import validate_mission

            s["phased_mission"] = validate_mission(deps["mission"])
        if kind == "system":
            if s["plot_view"] not in system.VIEWS:
                raise ValueError("Choose a supported system chart.")
            result = system.calculate(s, s)
            module = system
            figure = system.chart(result, s["plot_view"], s["show_ci"])
        else:
            if not isinstance(s["rules"], dict) or any(
                not isinstance(v, dict) for v in s["rules"].values()
            ):
                raise ValueError("Enter allocation rules for installed parts.")
            result = allocation.calculate(tree, s)
            module = allocation
            figure = allocation.chart(result)
    packed = pack(result)
    packed.setdefault("fits", {})
    packed.setdefault("notices", [])
    if kind == "system":
        from system_uncertainty import contribution_rows

        packed["uncertainty_contributions"] = table(
            pd.DataFrame(contribution_rows(result.uncertainty))
        )
    return (
        s,
        packed,
        getattr(module, "NOTES", getattr(module, "ASSUMPTIONS", [])),
        json.loads(figure.to_json()),
    )
