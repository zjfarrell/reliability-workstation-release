"""Linked drafts preserve original targets, units and owner identities."""

import pytest
from test_integration_bridge import request as life_request
from test_integration_tools import request as tool_request

from integration_bridge import calculate_life, calculate_tool
from integration_handoffs import create


@pytest.fixture(scope="module")
def life():
    return calculate_life(life_request())["run"]


def project():
    return {
        "parts": [{"id": "part-1", "name": "Pump", "revision": "A"}],
        "systems": [{"id": "system-1", "name": "Assembly"}],
    }


def test_allocation_creates_targeted_owned_drafts(life):
    run = calculate_tool(tool_request("system_allocation", life))["run"]
    for kind in ["planning", "life"]:
        result = create(
            {
                "project": project(),
                "run": run,
                "operation": "allocation",
                "kind": kind,
                "group_ids": [run["result"]["groups"][0]["id"]],
            }
        )
        a = result["assets"][-1]["asset"]
        assert a["owner_id"] == "part-1"
        assert a["dependencies"]["allocation"]["run_id"] == run["id"]
        assert a["settings"]["unit"] == run["settings"]["unit"]
        if kind == "planning":
            assert a["settings"]["reliability"] == run["result"]["groups"][0]["reliability"] * 100
    with pytest.raises(ValueError, match="revision"):
        create(
            {
                "project": {**project(), "parts": [{"id": "part-1", "revision": "B"}]},
                "run": run,
                "operation": "allocation",
                "kind": "planning",
                "group_ids": [run["result"]["groups"][0]["id"]],
            }
        )


def test_mission_test_plan_pins_complete_protocol(life):
    run = calculate_tool(tool_request("mission", life))["run"]
    result = create({"project": project(), "run": run, "operation": "mission_plan"})
    a = result["assets"][-1]["asset"]
    assert a["owner_id"] == run["owner"]["id"]
    assert a["dependencies"]["protocol"]["run_id"] == run["id"]
    assert a["settings"]["mission"] == run["result"]["timeline"]["data"][-1][1]


def test_mechanism_alt_handoff_uses_physical_units_and_empty_observations(life):
    req = tool_request("physics_mechanism", life)
    req["settings"].update(mechanism="Hallberg–Peck", temp_unit="°F")
    run = calculate_tool(req)["run"]
    result = create({"project": project(), "run": run, "operation": "mechanism_alt"})
    a = result["assets"][-1]["asset"]
    d = result["assets"][0]["asset"]
    assert a["workspace"] == "alt_dual"
    assert a["settings"]["stress_unit"] == "°F"
    assert a["settings"]["stress_unit2"] == "%RH"
    assert d["rows"] == []
    assert d["owner_id"] == run["owner"]["id"]


def test_model_catalog_and_maintenance_duration_handoffs(life):
    from integration_handoffs import model_catalog

    options = model_catalog([life])["sources"]
    source = next(o for o in options if o["model"] == "Weibull")
    assert source["can_pin"] and source["can_duration"] and source["can_maintenance"]
    for action in ["model_duration", "model_maintenance"]:
        result = create(
            {"project": project(), "run": life, "operation": action, "model": "Weibull"}
        )
        asset = result["assets"][-1]["asset"]
        assert asset["owner_id"] == life["owner"]["id"]
        assert asset["dependencies"]["source"]["run_id"] == life["id"]
