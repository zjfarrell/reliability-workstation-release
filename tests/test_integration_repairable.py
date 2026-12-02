"""Growth models, diagnostics and MTBF projections use the original repairable engines."""

import json
from copy import deepcopy

import pytest
from test_integration_bridge import request as life_request

import repairable
import repairable_diagnostics
import repairable_methods
from integration_bridge import calculate_tool
from integration_repairable import configuration
from snapshots import pack, table


def request():
    req = {
        **life_request(),
        "tool": "repairable",
        "settings": deepcopy(configuration()["values"]),
        "dependencies": {},
        "sources": [],
    }
    req["owner"]["kind"] = "system"
    for row in req["settings"]["rows"]:
        if row["Status"] == "End":
            row["Time"] = 1500.0
    return req


@pytest.mark.parametrize("method", repairable_methods.METHODS)
@pytest.mark.parametrize("plot", repairable_methods.PLOTS)
def test_growth_methods_and_all_original_plots(method, plot):
    req = request()
    settings = req["settings"]
    settings.update(growth_method=method, plot_view=plot, forecast_multiple=2.0, show_hpp=True)
    if method == "Duane regression":
        settings["history_scope"] = settings["rows"][0]["System"]
    before = deepcopy(req)
    run = calculate_tool(req)["run"]
    expected = repairable.analyze(
        repairable.data_frame(settings["rows"]),
        settings["confidence"],
        method,
        settings["history_scope"],
    )
    packed = pack(expected)
    for key, value in packed.items():
        if key not in {"build_provenance", "notices"}:
            assert run["result"][key] == value
    counts, events, _ = repairable_diagnostics.tables(expected)
    assert run["result"]["diagnostic_counts"] == table(counts)
    assert run["result"]["diagnostic_events"] == table(events)
    view = {key: settings[key] for key in repairable.VIEW}
    assert run["plot"] == json.loads(
        repairable.chart(expected, unit=settings["unit"], **view).to_json()
    )
    assert run["view"] == view
    assert req == before
    json.dumps(run, allow_nan=False)


@pytest.mark.parametrize("kind", ["Instantaneous", "Cumulative"])
def test_target_plan_and_diagnostic_system_are_preserved(kind):
    req = request()
    req["settings"].update(
        target_enabled=True,
        target_kind=kind,
        target_mtbf=500.0,
        diagnostic_system=req["settings"]["rows"][0]["System"],
    )
    run = calculate_tool(req)["run"]
    result = repairable.analyze(repairable.data_frame(req["settings"]["rows"]))
    assert run["result"]["mtbf_target"] == repairable_methods.target_plan(result, 500.0, kind)
    counts, _, _ = repairable_diagnostics.tables(result, req["settings"]["diagnostic_system"])
    assert run["result"]["diagnostic_counts"] == table(counts)


@pytest.mark.parametrize(
    "change",
    [
        {"plot_view": "Unknown"},
        {"growth_method": "Unknown"},
        {"show_hpp": "yes"},
        {"rows": []},
        {"history_scope": "Missing system"},
        {"diagnostic_system": "Missing system"},
    ],
)
def test_bad_controls_and_missing_histories_do_not_silently_fall_back(change):
    req = request()
    req["settings"].update(change)
    with pytest.raises(ValueError):
        calculate_tool(req)
