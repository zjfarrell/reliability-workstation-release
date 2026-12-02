"""Engine parity, pinned dependencies, and input boundaries for the React tools."""

import json
from copy import deepcopy
from typing import Any

import pytest
from test_integration_bridge import request as life_request

from integration_bridge import calculate_life, calculate_tool
from integration_tools import tool_catalog


@pytest.fixture(scope="module")
def source():
    return calculate_life(life_request())["run"]


def request(kind, source) -> dict[str, Any]:
    spec = next(t for t in tool_catalog() if t["id"] == kind)
    owner = {
        "kind": spec["owner"],
        "id": "part-1" if spec["owner"] == "part" else "system-1",
        "name": "Demo",
    }
    dependencies: dict[str, Any] = {}
    if spec.get("tree"):
        dependencies["tree"] = {
            "id": "root",
            "kind": "series",
            "children": [
                {
                    "id": "node",
                    "kind": "part",
                    "part_id": "part-1",
                    "reference": {"run_id": source["id"], "model": "Weibull"},
                }
            ],
        }
    if spec.get("source"):
        dependencies["source"] = {"run_id": source["id"], "model": "Weibull"}
    return {
        **life_request(),
        "tool": kind,
        "owner": owner,
        "settings": deepcopy(spec["values"]),
        "dependencies": dependencies,
        "sources": [source],
        "parts": [{"id": "part-1", "name": "Pump", "revision": "A"}],
    }


@pytest.mark.parametrize("kind", [t["id"] for t in tool_catalog() if not t.get("comparison")])
def test_each_tool_produces_reopenable_finite_snapshot(kind, source):
    from snapshots import unpack

    req = request(kind, source)
    original = deepcopy(req)
    run = calculate_tool(req)["run"]
    assert req == original
    assert run["workspace"] == kind
    assert run["input_revision"] == 3
    assert run["result"]["build_provenance"]["packages"]["reliability"] == "0.9.0"
    assert unpack(run["result"]).workspace == kind
    json.dumps(run, allow_nan=False)


def test_system_parallel_comparison_and_allocation(source):
    req = request("system", source)
    baseline = calculate_tool(req)["run"]
    tree = req["dependencies"]["tree"]
    tree["kind"] = "parallel"
    tree["children"].append({**deepcopy(tree["children"][0]), "id": "second"})
    alternative = calculate_tool(req)["run"]
    r = baseline["result"]["reliability"]
    assert alternative["result"]["reliability"] == pytest.approx(1 - (1 - r) ** 2)
    compare = request("system_comparison", source)
    compare["sources"] = [baseline, alternative]
    compare["dependencies"] = {"designs": [baseline["id"], alternative["id"]]}
    result = calculate_tool(compare)["run"]
    assert len(result["result"]["comparison"]["data"]) == 2
    assert result["dependencies"]["designs"][0] == baseline["id"]
    allocation = request("system_allocation", source)
    del allocation["dependencies"]["tree"]["children"][0]["reference"]
    assert calculate_tool(allocation)["run"]["settings"]["method"] == "Equal"


def test_binomial_planning_matches_independent_closed_form(source):
    from math import ceil, log

    run = calculate_tool(request("planning", source))["run"]
    assert run["result"]["units"] == ceil(log(0.1) / log(0.95))


def test_maintenance_pins_scale_shape_and_original_units(source):
    req = request("maintenance", source)
    req["settings"].update(alpha=1.0, beta=1.0, unit="days")
    run = calculate_tool(req)["run"]
    fit = source["result"]["fits"]["Weibull"]["parameters"]
    assert run["result"]["alpha"] == fit["alpha"]
    assert run["result"]["beta"] == fit["beta"]
    assert run["settings"]["unit"] == "hours"


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown_field",
        "null_number",
        "bool_number",
        "wrong_owner",
        "unknown_dependency",
        "foreign_source",
        "missing_source",
        "fake_part",
        "missing_fit",
    ],
)
def test_invalid_inputs_and_references_are_rejected(source, mutation):
    req = request("system" if mutation in {"fake_part", "missing_fit"} else "mission", source)
    if mutation == "unknown_field":
        req["settings"]["mission_source"] = {}
    if mutation == "null_number":
        req["settings"]["confidence"] = None
    if mutation == "bool_number":
        req["settings"]["confidence"] = True
    if mutation == "wrong_owner":
        req["owner"]["kind"] = "system"
    if mutation == "unknown_dependency":
        req["dependencies"]["anything"] = {}
    if mutation == "foreign_source":
        req["owner"]["id"] = "other-part"
    if mutation == "missing_source":
        req["sources"] = []
    if mutation == "fake_part":
        req["dependencies"]["tree"]["children"][0]["part_id"] = "unknown"
    if mutation == "missing_fit":
        req["dependencies"]["tree"]["children"][0]["reference"]["model"] = "Normal"
    with pytest.raises(ValueError):
        calculate_tool(req)


@pytest.mark.parametrize("kind", [t["id"] for t in tool_catalog() if not t.get("comparison")])
def test_frozen_tool_plots_render_from_saved_snapshot(kind, source):
    from integration_plots import saved_plot

    run = calculate_tool(request(kind, source))["run"]
    run.pop("plot", None)
    plot = saved_plot(run)["plot"]
    assert plot["data"]
    if kind == "explorer":
        assert len(plot["views"]) == 5
