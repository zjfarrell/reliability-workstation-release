"""Alternate designs, load conventions and every original physics chart."""

import json
from copy import deepcopy
from importlib import import_module

import pytest
from test_integration_tools import request as tool_request

from integration_bridge import calculate_tool
from integration_physics import MODULES, PLOTS, configuration
from snapshots import pack


@pytest.mark.parametrize("kind,plot", [(k, p) for k, plots in PLOTS.items() for p in plots])
@pytest.mark.parametrize("compare", [False, True])
def test_every_chart_and_comparison_matches_original(kind, plot, compare):
    req = tool_request(kind, {"id": "unused"})
    req["settings"].update(
        compare_enabled=compare, selected="Design B" if compare else "Design A", plot_view=plot
    )
    if kind == "physics":
        req["settings"].update(
            a_source="Specified curve",
            b_model="Semi-log (library S–N)",
            a_limit_enabled=True,
            b_load_factor=1.2,
            show_ci=False,
        )
    elif kind == "physics_strain":
        req["settings"].update(
            input_mode="Stress amplitude",
            stress_amplitude=500,
            correction="SWT",
            strain_mean_stress=100,
            show_components=False,
        )
    else:
        req["settings"].update(
            endpoint="Target crack size", b_geometry="Centre", show_simplified=True
        )
    original = deepcopy(req)
    run = calculate_tool(req)["run"]
    module = import_module(MODULES[kind])
    expected = module.calculate(run["settings"])
    assert run["result"]["comparison"] == pack(expected)["comparison"]
    assert run["plot"] == json.loads(module.chart(expected, **run["view"]).to_json())
    assert req == original
    json.dumps(run, allow_nan=False)


@pytest.mark.parametrize("correction", ["None", "Morrow", "Modified Morrow", "SWT"])
def test_all_mean_stress_corrections(correction):
    req = tool_request("physics_strain", {"id": "unused"})
    req["settings"].update(correction=correction, strain_mean_stress=100)
    run = calculate_tool(req)["run"]
    assert len(run["result"]["comparison"]["data"]) == 1


@pytest.mark.parametrize("kind", MODULES)
def test_controls_and_invalid_options(kind):
    module = import_module(MODULES[kind])
    assert set(configuration(kind)["values"]) == set(module.SETTINGS) | set(module.VIEW)
    req = tool_request(kind, {"id": "unused"})
    req["settings"]["plot_view"] = "unsupported"
    with pytest.raises(ValueError, match="supported option"):
        calculate_tool(req)
