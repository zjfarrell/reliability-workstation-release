"""Explorer parity with the original Streamlit engine across non-default workflows."""

import json
from copy import deepcopy

import pytest
from test_integration_bridge import request as life_request

import explorer
from integration_bridge import calculate_life, calculate_tool
from integration_explorer import configuration, settings_from_request
from integration_tools import tool_catalog
from snapshots import pack


def request():
    return {
        **life_request(),
        "tool": "explorer",
        "settings": deepcopy(configuration()["values"]),
        "dependencies": {},
        "sources": [],
    }


def without_provenance(result):
    result = deepcopy(result)
    result.pop("build_provenance", None)
    result.pop("fits", None)
    return result


@pytest.mark.parametrize("model", explorer.STANDARD_MODELS)
def test_every_distribution_matches_streamlit_calculations_and_all_five_plots(model):
    req = request()
    req["settings"]["e_model"] = model
    if model == "Beta":
        req["settings"].update(unit="fraction", target=0.5, age=0.25)
    before = deepcopy(req)
    run = calculate_tool(req)["run"]
    expected_settings = settings_from_request(req)
    expected = explorer.calculate(expected_settings)
    assert req == before
    assert without_provenance(run["result"]) == without_provenance(pack(expected))
    assert set(run["plot"]["views"]) == set(explorer.PLOTS)
    for name in explorer.PLOTS:
        expected_plot = json.loads(
            explorer.chart(expected, unit=expected_settings["unit"], plot_view=name).to_json()
        )
        assert run["plot"]["views"][name] == expected_plot
    json.dumps(run, allow_nan=False)


def test_comparison_uses_independent_parameter_banks_and_retains_inactive_values():
    req = request()
    req["settings"].update(compare_enabled=True, e_model="Normal", c_model="Exponential 2P")
    req["settings"]["e_parameters"]["Normal"] = {"mu": 100.0, "sigma": 5.0}
    req["settings"]["c_parameters"]["Exponential 2P"] = {"Lambda": 0.02, "gamma": 20.0}
    req["settings"]["e_parameters"]["Weibull"]["alpha"] = 2345.0
    run = calculate_tool(req)["run"]
    assert [s["model"] for s in run["result"]["scenarios"]] == ["Normal", "Exponential 2P"]
    assert len(run["plot"]["views"]["Density"]["data"]) == 2
    assert run["settings"]["e_parameters"]["Weibull"]["alpha"] == 2345.0
    assert run["settings"]["c_parameters"]["Weibull"]["alpha"] == 1000.0


def test_sampling_seed_censoring_and_negative_times_match_original():
    req = request()
    req["settings"].update(sample_size=40, seed=123, censor_enabled=True, censor_time=500.0)
    first = calculate_tool(req)["run"]
    second = calculate_tool(req)["run"]
    assert first["result"]["sample"] == second["result"]["sample"]
    data = first["result"]["sample"]["data"]
    assert any(row[1] == "Censored" for row in data)
    assert all(row[0] <= 500 for row in data)
    req["settings"].update(e_model="Normal", censor_enabled=False)
    req["settings"]["e_parameters"]["Normal"].update(mu=0.0, sigma=2.0)
    negative = calculate_tool(req)["run"]
    assert any(row[0] < 0 for row in negative["result"]["sample"]["data"])
    assert any("negative" in note for note in negative["result"]["notices"])


@pytest.mark.parametrize(
    "model,unit", [("Normal", "minutes"), ("Gamma", "years"), ("Beta", "fraction")]
)
def test_simulated_samples_can_be_fitted_in_life_data_with_their_model_and_unit(model, unit):
    req = request()
    req["settings"].update(e_model=model, unit=unit, target=0.5, age=0.25)
    source = calculate_tool(req)["run"]
    sample = source["result"]["sample"]
    fit_request = life_request()
    fit_request["rows"] = [dict(zip(sample["columns"], row, strict=True)) for row in sample["data"]]
    fit_request["settings"].update(models=[model], unit=unit.capitalize())
    fit_request["engineering_evidence"].update(
        reference=f"Distribution Explorer run {source['id']}"
    )
    fitted = calculate_life(fit_request)["run"]
    assert model in fitted["result"]["fits"]
    assert fitted["settings"]["unit"] == unit
    assert fitted["engineering_evidence"]["origin"] == "Synthetic"
    assert source["id"] in fitted["engineering_evidence"]["reference"]


def test_saved_fit_copy_tracks_original_parameters_and_edits():
    source = calculate_life(life_request())["run"]
    req = request()
    req["sources"] = [source]
    req["dependencies"] = {"e_source": {"run_id": source["id"], "model": "Weibull"}}
    parameters = source["result"]["fits"]["Weibull"]["parameters"]
    req["settings"]["e_parameters"]["Weibull"] = {k: parameters[k] for k in ["alpha", "beta"]}
    copied = calculate_tool(req)["run"]
    assert any("parameters from" in n for n in copied["result"]["notices"])
    req["settings"]["e_parameters"]["Weibull"]["alpha"] *= 2
    modified = calculate_tool(req)["run"]
    assert any("modified from" in n for n in modified["result"]["notices"])
    assert modified["settings"]["e_source"]["parameters"]["alpha"] == parameters["alpha"]
    req["owner"]["id"] = "different-part"
    with pytest.raises(ValueError, match="belong"):
        calculate_tool(req)


@pytest.mark.parametrize(
    "change",
    ["beta_unit", "bool_shape", "unknown_model", "bad_sample", "forged_source", "blank_parameter"],
)
def test_invalid_inputs_do_not_silently_fall_back_to_weibull(change):
    req = request()
    if change == "beta_unit":
        req["settings"]["e_model"] = "Beta"
    if change == "bool_shape":
        req["settings"]["e_parameters"]["Weibull"]["beta"] = True
    if change == "unknown_model":
        req["settings"]["e_model"] = "unknown"
    if change == "bad_sample":
        req["settings"]["sample_size"] = 0
    if change == "forged_source":
        req["settings"]["e_source"] = {"parameters": {}}
    if change == "blank_parameter":
        req["settings"]["e_parameters"]["Weibull"]["alpha"] = ""
    with pytest.raises(ValueError):
        calculate_tool(req)


def test_catalog_and_old_weibull_snapshots_remain_compatible():
    catalog = next(t for t in tool_catalog() if t["id"] == "explorer")
    assert catalog["explorer"]["models"] == list(explorer.STANDARD_MODELS)
    req = request()
    req["settings"] = {"scale": 400.0, "shape": 3.0}
    run = calculate_tool(req)["run"]
    assert run["result"]["scenarios"][0]["parameters"] == {"alpha": 400.0, "beta": 3.0}
