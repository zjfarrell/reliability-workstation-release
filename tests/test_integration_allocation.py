"""Pinned allocation targets remain requirements until supported by saved evidence."""

from copy import deepcopy

import pytest
from test_integration_bridge import request as life_request
from test_integration_tools import request as tool_request

from integration_bridge import calculate_life, calculate_tool
from integration_life import configuration


@pytest.fixture(scope="module")
def allocation():
    life = calculate_life(life_request())["run"]
    req = tool_request("system_allocation", life)
    req["parts"][0]["revision"] = ""
    return calculate_tool(req)["run"]


def linked_request(allocation):
    req = tool_request("planning", allocation)
    g = allocation["result"]["groups"][0]
    req["sources"] = [allocation]
    req["dependencies"] = {"allocation": {"run_id": allocation["id"], "group_id": g["id"]}}
    req["settings"].update(
        reliability=g["reliability"] * 100,
        confidence=g["confidence"] * 100,
        mission=allocation["settings"]["mission"],
        conditions=allocation["settings"]["conditions"],
        criterion=allocation["settings"]["criterion"],
    )
    return req


def test_plan_outcomes_and_changed_conditions_are_distinguished(allocation):
    req = linked_request(allocation)
    original = deepcopy(req)
    planned = calculate_tool(req)["run"]
    assert planned["allocation_assessment"]["status"] == "Plan only · no test outcomes"
    assert planned["allocation_requirement"]["allocation_run_id"] == allocation["id"]
    assert req == original
    req["settings"].update(
        mode="Evaluate a test", sample_size=planned["result"]["units"], observed_failures=0
    )
    observed = calculate_tool(req)["run"]
    assert observed["allocation_assessment"]["status"] == "Test lower bound meets target"
    assert "allocated_requirement" in observed["result"]
    req["settings"]["conditions"] = "Different test conditions"
    assert (
        calculate_tool(req)["run"]["allocation_assessment"]["status"]
        == "Plan inputs differ from allocated requirement"
    )


def test_life_evidence_retains_target_and_uses_original_bound(allocation):
    from allocation_workflow import assessment

    req = life_request()
    req["settings"] = configuration()["values"]
    req["sources"] = [allocation]
    req["dependencies"] = linked_request(allocation)["dependencies"]
    run = calculate_life(req)["run"]
    assert run["allocation_assessment"] == assessment(run)
    assert run["allocation_assessment"]["point"] is not None
    assert run["dependencies"]["allocation"]["run_id"] == allocation["id"]


@pytest.mark.parametrize("change", ["part", "revision", "source", "group"])
def test_foreign_stale_and_unavailable_requirements_rejected(allocation, change):
    req = linked_request(allocation)
    if change == "part":
        req["owner"]["id"] = "other-part"
    elif change == "revision":
        req["owner"]["revision"] = "new"
    elif change == "source":
        req["sources"] = []
    else:
        req["dependencies"]["allocation"]["group_id"] = "missing"
    with pytest.raises(ValueError):
        calculate_tool(req)
