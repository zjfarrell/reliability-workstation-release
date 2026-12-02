"""Mission prediction, channel transformations and saved-source contracts."""

import json
from copy import deepcopy

import pytest
from test_integration_alt import request as alt_request
from test_integration_bridge import request as life_request
from test_integration_tools import request as tool_request

import mission_workspace as mission
from integration_bridge import calculate_life, calculate_tool
from integration_mission import configuration, model_options, profile_operation
from snapshots import pack, unpack


@pytest.mark.parametrize("kind", ["life", "alt", "alt_dual", "repairable", "physics_mechanism"])
@pytest.mark.parametrize("plot", ["Prediction", "Profile"])
def test_all_source_families_charts_and_fractional_profiles(kind, plot):
    life = calculate_life(life_request())["run"]
    source = (
        life
        if kind == "life"
        else calculate_tool(alt_request(kind == "alt_dual"))["run"]
        if kind.startswith("alt")
        else calculate_tool(tool_request(kind, life))["run"]
    )
    option = model_options([source])["sources"][0]
    profile = deepcopy(option["profile"])
    first = {**profile["rows"][0], "Block": "Operating", "Duration": 100, "Duty": 0.5}
    profile["rows"] = [first, {**first, "Block": "Idle", "Duration": 20, "Duty": 0}]
    req = tool_request("mission", life)
    req["settings"].update(profile=profile, repetitions=1.5, plot_view=plot, show_ci=False)
    req["sources"] = [source]
    req["dependencies"] = {"source": {"run_id": source["id"], "model": option["model"]}}
    original = deepcopy(req)
    run = calculate_tool(req)["run"]
    expected = mission.calculate(run["settings"])
    assert run["result"]["timeline"] == pack(expected)["timeline"]
    expected_chart = (
        mission.profile_chart(expected) if plot == "Profile" else mission.chart(expected, False)
    )
    assert run["plot"] == json.loads(expected_chart.to_json())
    assert expected.timeline.Elapsed.iloc[-1] == 180
    assert unpack(run["result"]).source["run_id"] == source["id"]
    assert req == original
    json.dumps(run, allow_nan=False)


def test_channel_add_remove_and_physical_unit_conversion():
    profile = configuration()["values"]["profile"]
    added = profile_operation(
        {
            "profile": profile,
            "operation": "add",
            "kind": "Temperature",
            "unit": "°C",
            "name": "Ambient",
        }
    )["profile"]
    assert added["rows"][0]["Stress1"] is None
    added["rows"][0]["Stress1"] = 25
    converted = profile_operation(
        {"profile": added, "operation": "channel_unit", "index": 0, "unit": "°F"}
    )["profile"]
    assert converted["rows"][0]["Stress1"] == pytest.approx(77)
    assert added["rows"][0]["Stress1"] == 25
    days = profile_operation({"profile": converted, "operation": "time_unit", "unit": "days"})[
        "profile"
    ]
    assert days["rows"][0]["Duration"] == pytest.approx(100 / 24)
    removed = profile_operation({"profile": days, "operation": "remove", "index": 0})["profile"]
    assert removed["channels"] == [] and "Stress1" not in removed["rows"][0]
    with pytest.raises(ValueError):
        profile_operation({"profile": added, "operation": "channel_unit", "index": 0, "unit": "V"})


def test_source_catalog_excludes_unsupported_models_and_drafts_are_identified():
    req = life_request()
    req["settings"]["models"] = ["Normal", "Weibull"]
    run = calculate_life(req)["run"]
    assert [s["model"] for s in model_options([run])["sources"]] == ["Weibull"]
    request = tool_request("mission", run)
    draft = calculate_tool(request)["run"]
    assert draft["settings"]["profile"]["id"].startswith("draft-")
    assert "unsaved draft" in draft["settings"]["profile"]["name"]
