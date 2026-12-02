"""Maintenance policies and general-distribution stress–strength parity."""

import json
from copy import deepcopy

import pytest
from test_integration_bridge import request as life_request
from test_integration_tools import request as tool_request

import explorer
import maintenance
import minimal_repair
import stress_strength
from integration_bridge import calculate_life, calculate_tool
from integration_maintenance import configuration as maintenance_config
from integration_stress_strength import configuration as interference_config
from snapshots import pack


def request(kind, values):
    return {
        **life_request(),
        "tool": kind,
        "settings": deepcopy(values),
        "dependencies": {},
        "sources": [],
    }


def numerical(payload):
    return {k: v for k, v in payload.items() if k not in {"fits", "build_provenance"}}


@pytest.mark.parametrize("policy", ["Age replacement", minimal_repair.POLICY])
@pytest.mark.parametrize("beta", [0.5, 1.0, 2.5])
def test_maintenance_policy_and_no_finite_optimum_cases(policy, beta):
    req = request("maintenance", maintenance_config()["values"])
    req["settings"].update(maintenance_policy=policy, beta=beta, minimal_beta=beta)
    run = calculate_tool(req)["run"]
    expected = maintenance.calculate(run["settings"])
    assert numerical(run["result"]) == numerical(pack(expected))
    assert run["plot"] == json.loads(maintenance.chart(expected).to_json())
    assert run["assumptions"] == maintenance.notes(expected)
    if beta <= 1:
        assert run["result"]["optimal_interval"] is None


def test_minimal_repair_pins_power_law_source_and_rejects_lifetime_substitution():
    life = calculate_life(life_request())["run"]
    source = calculate_tool(tool_request("repairable", life))["run"]
    req = request("maintenance", maintenance_config()["values"])
    req["settings"].update(
        maintenance_policy=minimal_repair.POLICY, minimal_alpha=1, minimal_beta=1
    )
    req["dependencies"] = {"minimal_source": {"run_id": source["id"]}}
    req["sources"] = [source]
    run = calculate_tool(req)["run"]
    expected = minimal_repair.source_from_run(source)
    assert run["result"]["alpha"] == expected["alpha"]
    assert run["result"]["beta"] == expected["beta"]
    assert run["result"]["source"]["run_id"] == source["id"]
    req["dependencies"] = {"minimal_source": {"run_id": life["id"]}}
    req["sources"] = [life]
    with pytest.raises(ValueError, match="power-law"):
        calculate_tool(req)


@pytest.mark.parametrize("model", explorer.STANDARD_MODELS)
def test_stress_strength_all_standard_distributions_match_original(model):
    req = request("stress_strength", interference_config()["values"])
    req["settings"].update(
        s_model=model, t_model=model, unit="fraction" if model == "Beta" else "MPa"
    )
    run = calculate_tool(req)["run"]
    expected = stress_strength.calculate(run["settings"])
    assert numerical(run["result"]) == numerical(pack(expected))
    assert run["plot"] == json.loads(
        stress_strength.chart(expected, unit=req["settings"]["unit"]).to_json()
    )


@pytest.mark.parametrize("plot", ["Distribution overlap", "Failure contribution"])
def test_design_b_comparison_and_plot_selection_are_saved(plot):
    req = request("stress_strength", interference_config()["values"])
    req["settings"].update(
        compare_enabled=True,
        selected="Design B",
        plot_view=plot,
        show_overlap=False,
        u_model="Lognormal",
        v_model="Gamma",
    )
    run = calculate_tool(req)["run"]
    assert len(run["result"]["designs"]) == 2
    assert run["view"]["selected"] == "Design B"
    expected = stress_strength.calculate(run["settings"])
    assert run["plot"] == json.loads(
        stress_strength.chart(
            expected, unit="MPa", selected="Design B", plot_view=plot, show_overlap=False
        ).to_json()
    )


@pytest.mark.parametrize("source_kind", ["life", "explorer"])
def test_saved_parameters_retain_source_and_require_matching_units(source_kind):
    life = calculate_life(life_request())["run"]
    req = request("stress_strength", interference_config()["values"])
    source = (
        life if source_kind == "life" else calculate_tool(tool_request("explorer", life))["run"]
    )
    reference = {
        "run_id": source["id"],
        **({"model": "Weibull"} if source_kind == "life" else {"scenario": "Scenario A"}),
    }
    req["sources"] = [source]
    req["dependencies"] = {"s_source": reference}
    with pytest.raises(ValueError, match="shared unit"):
        calculate_tool(req)
    req["settings"]["unit"] = "hours"
    run = calculate_tool(req)["run"]
    assert run["settings"]["s_source"]["run_id"] == source["id"]
    assert any("modified" in note for note in run["result"]["notices"])
    req["owner"]["id"] = "another-part"
    with pytest.raises(ValueError, match="belong"):
        calculate_tool(req)


@pytest.mark.parametrize(
    "settings", [{"unit": 2}, {"s_model": "unknown"}, {"s_source": {}}, {"compare_enabled": "yes"}]
)
def test_invalid_interference_inputs_are_not_silently_defaulted(settings):
    req = request("stress_strength", interference_config()["values"])
    req["settings"].update(settings)
    with pytest.raises(ValueError):
        calculate_tool(req)
