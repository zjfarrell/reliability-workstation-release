"""System plots, ALT leaves, allocation rules and explicit comparison baseline."""

import json
from copy import deepcopy

import pytest
from test_integration_alt import request as alt_request
from test_integration_bridge import request as life_request
from test_integration_tools import request as tool_request

import system_allocation
import system_comparison
import system_reliability
from integration_bridge import calculate_life, calculate_tool
from integration_systems import context
from snapshots import pack


@pytest.fixture(scope="module")
def life():
    return calculate_life(life_request())["run"]


@pytest.mark.parametrize("mode", ["RBD", "Fault tree"])
def test_diagram_reuses_original_layout_selection_and_saved_values(life, mode):
    from integration_systems import diagram
    from system_canvas import svg

    req = tool_request("system", life)
    run = calculate_tool(req)["run"]
    tree = run["settings"]["tree"]
    nodes = list(system_reliability.walk(tree))
    table = run["result"]["comparison"]
    index = table["columns"].index("Reliability")
    values = {node["id"]: row[index] for node, row in zip(nodes, table["data"], strict=True)}
    result = diagram({**req, "mode": mode, "selected": nodes[-1]["id"], "run": run})
    assert result["has_values"]
    assert result["svg"] == svg(tree, mode, nodes[-1]["id"], values)
    req["dependencies"]["tree"]["children"] = []
    assert not diagram({**req, "mode": mode, "run": run})["has_values"]


def test_diagram_escapes_user_labels_and_rejects_unknown_mode(life):
    from integration_systems import diagram

    req = tool_request("system", life)
    req["dependencies"]["tree"]["name"] = "<script>bad()</script>"
    assert "<script>" not in diagram(req)["svg"]
    with pytest.raises(ValueError, match="diagram"):
        diagram({**req, "mode": '<svg onload="bad()">'})


@pytest.mark.parametrize("plot", system_reliability.VIEWS)
def test_every_system_chart_matches_original(life, plot):
    req = tool_request("system", life)
    req["settings"].update(plot_view=plot, show_ci=False)
    tree = req["dependencies"]["tree"]
    tree.update(kind="koon", k=2)
    tree["children"] += [
        {**deepcopy(tree["children"][0]), "id": "second"},
        {**deepcopy(tree["children"][0]), "id": "third"},
    ]
    run = calculate_tool(req)["run"]
    expected = system_reliability.calculate(run["settings"], run["view"])
    assert run["plot"] == json.loads(system_reliability.chart(expected, plot, False).to_json())
    assert run["result"]["reliability"] == pack(expected)["reliability"]
    assert "uncertainty_contributions" in run["result"]


@pytest.mark.parametrize("method", ["Equal", "ARINC", "FOO"])
def test_method_scores_fixed_targets_and_basis(life, method):
    req = tool_request("system_allocation", life)
    tree = req["dependencies"]["tree"]
    tree["children"].append(
        {"id": "second", "kind": "part", "part_id": "part-2", "name": "Alternate"}
    )
    req["parts"].append({"id": "part-2", "name": "Alternate", "revision": "B"})
    groups = context(req)["groups"]
    req["settings"].update(
        method=method,
        basis="Comparable mission history",
        rules={
            groups[0]["id"]: {
                "historical_failure": 2,
                "complexity": 2,
                "technology": 3,
                "operating_time": 4,
                "environment": 5,
            },
            groups[1]["id"]: {"fixed": 99},
        },
    )
    run = calculate_tool(req)["run"]
    expected = system_allocation.calculate(run["settings"]["tree"], run["settings"])
    assert run["result"]["groups"] == pack(expected)["groups"]
    assert run["settings"]["basis"] == "Comparable mission history"
    assert run["result"]["groups"][1]["reliability"] == 0.99


def test_alt_pinned_conditions_are_available_in_system_and_allocation(life):
    alt = calculate_tool(alt_request(True))["run"]
    req = tool_request("system", life)
    req["sources"] = [alt]
    req["dependencies"]["tree"]["children"][0]["reference"] = {
        "run_id": alt["id"],
        "model": next(iter(alt["result"]["fits"])),
    }
    run = calculate_tool(req)["run"]
    assert run["settings"]["tree"]["children"][0]["source"]["kind"] == "alt"
    assert context(req)["groups"][0]["conditions"]["use_stress2"] == alt["view"]["use_stress2"]


def test_comparison_baseline_and_failure_probability(life):
    req = tool_request("system", life)
    baseline = calculate_tool(req)["run"]
    req["dependencies"]["tree"]["kind"] = "parallel"
    req["dependencies"]["tree"]["children"].append(
        {**deepcopy(req["dependencies"]["tree"]["children"][0]), "id": "second"}
    )
    candidate = calculate_tool(req)["run"]
    req = tool_request("system_comparison", life)
    req["sources"] = [baseline, candidate]
    req["dependencies"] = {"designs": [baseline["id"], candidate["id"]]}
    req["settings"].update(
        baseline=candidate["id"], plot_view="Failure probability (CDF)", show_ci=False
    )
    run = calculate_tool(req)["run"]
    expected = system_comparison.calculate(
        [
            {
                "id": r["id"],
                "name": r["analysis_name"],
                "revision": str(r["input_revision"]),
                "tree": r["settings"]["tree"],
            }
            for r in [baseline, candidate]
        ],
        run["settings"],
    )
    assert run["plot"] == json.loads(
        system_comparison.chart(expected, "Failure probability (CDF)", False).to_json()
    )
    assert run["settings"]["baseline"] == candidate["id"]
    assert run["view"]["plot_view"] == "Failure probability (CDF)"
