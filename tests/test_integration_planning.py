"""Exercise non-default planning workflows through the actual web adapter."""

import json
from copy import deepcopy

import pytest
from test_integration_bridge import request as life_request
from test_integration_tools import request as tool_request

import duration_planning
import mean_planning
import planning
import sequential_planning
from integration_bridge import calculate_life, calculate_tool
from integration_planning import configuration, settings_from_request
from snapshots import pack, unpack


def request():
    return {
        **life_request(),
        "tool": "planning",
        "settings": deepcopy(configuration()["values"]),
        "dependencies": {},
        "sources": [],
    }


def assert_parity(req, calculate, chart):
    before = deepcopy(req)
    run = calculate_tool(req)["run"]
    expected = calculate(settings_from_request(req))
    actual = deepcopy(run["result"])
    actual.pop("fits", None)
    actual.pop("build_provenance", None)
    frozen = pack(expected)
    frozen.pop("build_provenance", None)
    frozen.setdefault("notices", [])
    assert actual == frozen
    assert run["plot"] == json.loads(chart(expected).to_json())
    assert req == before
    assert unpack(run["result"]).workspace == "planning"
    return run


@pytest.mark.parametrize("mode", ["Plan a test", "Evaluate a test"])
def test_binomial_modes_with_failures(mode):
    req = request()
    req["settings"].update(mode=mode, allowed_failures=3, sample_size=100, observed_failures=4)
    assert_parity(req, planning.calculate_plan, planning.plan_chart)


@pytest.mark.parametrize("solve", ["Test duration", "Sample size"])
def test_assumed_shape_duration_modes(solve):
    req = request()
    req["settings"].update(
        mode="Plan test duration",
        duration_solve=solve,
        duration_source_mode="Assumed shape",
        duration_beta=2.5,
    )
    assert_parity(req, duration_planning.calculate_duration, duration_planning.duration_chart)


def test_blank_dormant_duration_does_not_block_other_tasks():
    req = request()
    req["settings"].update(duration_time="", duration_beta="")
    assert calculate_tool(req)["run"]["result"]["units"] == 45
    req["settings"].update(
        mode="Plan test duration", duration_source_mode="Assumed shape", duration_beta=2
    )
    assert calculate_tool(req)["run"]["result"]["duration"] > 0
    req["settings"].update(duration_solve="Sample size")
    with pytest.raises(ValueError):
        calculate_tool(req)


@pytest.mark.parametrize("solve", mean_planning.SOLVES)
@pytest.mark.parametrize("ending", mean_planning.ENDINGS)
@pytest.mark.parametrize("interval", mean_planning.INTERVALS)
def test_mean_life_solve_stopping_and_interval_combinations(solve, ending, interval):
    req = request()
    req["settings"].update(
        mode="MTBF / MTTF",
        mean_measure="MTBF",
        mean_solve=solve,
        mean_ending=ending,
        mean_interval=interval,
        mean_failures=2,
    )
    assert_parity(req, mean_planning.calculate_mean, mean_planning.mean_chart)


@pytest.mark.parametrize("outcomes", ["", "P, F, P", ",".join(["P"] * 100), ",".join(["F"] * 20)])
def test_sequential_wait_continue_accept_and_reject(outcomes):
    req = request()
    req["settings"].update(mode="Sequential testing", seq_outcomes=outcomes)
    assert_parity(
        req, sequential_planning.calculate_sequential, sequential_planning.sequential_chart
    )


@pytest.mark.parametrize("kind", ["life", "alt"])
def test_duration_uses_pinned_owned_weibull_fit(kind):
    life = calculate_life(life_request())["run"]
    source = life if kind == "life" else calculate_tool(tool_request("alt", life))["run"]
    model = next(iter(source["result"]["fits"]))
    req = request()
    req["settings"].update(mode="Plan test duration")
    req["dependencies"] = {"source": {"run_id": source["id"], "model": model}}
    req["sources"] = [source]
    run = assert_parity(req, duration_planning.calculate_duration, duration_planning.duration_chart)
    assert run["result"]["source"]["run_id"] == source["id"]
    req["owner"]["id"] = "foreign-part"
    with pytest.raises(ValueError, match="belong"):
        calculate_tool(req)


def test_mission_protocol_is_resolved_from_saved_result():
    life = calculate_life(life_request())["run"]
    mission = calculate_tool(tool_request("mission", life))["run"]
    req = request()
    req["dependencies"] = {"protocol": {"run_id": mission["id"]}}
    req["sources"] = [mission]
    run = calculate_tool(req)["run"]
    assert run["settings"]["mission_profile_source"]["run_id"] == mission["id"]
    timeline = mission["result"]["timeline"]
    assert run["settings"]["mission"] == timeline["data"][-1][timeline["columns"].index("Elapsed")]


def test_a_plan_cites_a_project_mission_as_its_operating_life():
    mission = {
        "id": "mission-leo",
        "name": "LEO 5-year",
        "version": 3,
        "phases": [
            {"id": "a", "name": "Ground storage", "duration": 2, "unit": "years"},
            {"id": "b", "name": "Launch", "duration": 365.25, "unit": "days"},
        ],
    }
    req = request()
    req["missions"] = [mission]
    req["settings"]["unit"] = "months"
    req["dependencies"] = {"mission": {"id": "mission-leo", "version": 3, "name": "LEO 5-year"}}
    run = calculate_tool(req)["run"]
    # The server sets the operating life from the phases, in the plan's unit.
    assert run["settings"]["mission"] == pytest.approx(36)
    cited = run["settings"]["mission_ref"]
    assert (cited["id"], cited["version"], cited["length"]) == ("mission-leo", 3, pytest.approx(36))
    req["settings"]["unit"] = "missions"
    assert calculate_tool(req)["run"]["settings"]["mission"] == 1
    for change, message in [
        ({"unit": "cycles"}, "time unit, or missions"),
        ({"version": 2}, "has changed"),
        ({"id": "gone"}, "active mission"),
    ]:
        bad = deepcopy(req)
        bad["settings"]["unit"] = change.get("unit", "months")
        bad["dependencies"]["mission"].update({k: v for k, v in change.items() if k != "unit"})
        with pytest.raises(ValueError, match=message):
            calculate_tool(bad)
    both = deepcopy(req)
    both["dependencies"]["protocol"] = {"run_id": "x"}
    with pytest.raises(ValueError, match="not both"):
        calculate_tool(both)


@pytest.mark.parametrize(
    "settings",
    [
        {"mode": "Unknown"},
        {"reliability": True},
        {"duration_source": {}},
        {"seq_outcomes": "P, maybe", "mode": "Sequential testing"},
    ],
)
def test_invalid_requests_are_rejected(settings):
    req = request()
    req["settings"].update(settings)
    with pytest.raises(ValueError):
        calculate_tool(req)
