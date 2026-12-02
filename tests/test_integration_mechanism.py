"""Every physical acceleration family, fitted data, unit changes and diagnostics."""

import json
from copy import deepcopy

import pytest
from test_integration_tools import request as tool_request

import eyring_models
import mechanism_models
from integration_bridge import calculate_tool
from integration_mechanism import configuration, context
from snapshots import pack


def request(model):
    req = tool_request("physics_mechanism", {"id": "unused"})
    req["settings"]["mechanism"] = model
    return req


@pytest.mark.parametrize("model", mechanism_models.MODELS)
@pytest.mark.parametrize("fitted", [False, True])
def test_all_families_comparison_fit_and_original_plot(model, fitted):
    req = request(model)
    s = req["settings"]
    s.update(compare_enabled=True, reference_enabled=True, thermal_reference_enabled=True)
    for selected in ["Design A", "Design B"]:
        s["selected"] = selected
        c = context(req)
        if fitted:
            s[c["bank_field"]][c["bank_key"]] = {
                "source": "Fit from data",
                "rows": c["example"],
                "fit": {"fabricated": True},
            }
    original = deepcopy(req)
    run = calculate_tool(req)["run"]
    expected = mechanism_models.calculate(run["settings"])
    assert run["result"]["comparison"] == pack(expected)["comparison"]
    assert run["plot"] == json.loads(mechanism_models.chart(expected, **run["view"]).to_json())
    assert len(expected.designs) == 2
    if fitted:
        assert "Design B coefficients" in run["result"]
        assert run["result"]["designs"][1]["fit"]["signature"]
    assert req == original
    json.dumps(run, allow_nan=False)


@pytest.mark.parametrize("form", eyring_models.FORMS)
@pytest.mark.parametrize("interaction", [False, True])
def test_eyring_forms_and_secondary_stress(form, interaction):
    req = request("Generalized Eyring")
    req["settings"].update(
        eyring_form=form, eyring_stress_type="Pressure", eyring_interaction=interaction
    )
    req["settings"]["eyring_plot_view"] = "Equivalent exposure vs test temperature"
    run = calculate_tool(req)["run"]
    assert run["plot"]["data"]


@pytest.mark.parametrize("model", ["Arrhenius", "Norris–Landzberg"])
def test_view_changes_reuse_only_trusted_fit_and_show_diagnostics(model, monkeypatch):
    import mechanism_fitting
    import thermal_fitting

    req = request(model)
    c = context(req)
    req["settings"][c["bank_field"]][c["bank_key"]] = {
        "source": "Fit from data",
        "rows": c["example"],
    }
    saved = calculate_tool(req)["run"]
    req["cached_result"] = saved["result"]
    req["settings"]["thermal_fit_diagnostics" if c["thermal"] else "mechanism_fit_diagnostics"] = (
        True
    )
    monkeypatch.setattr(
        thermal_fitting if c["thermal"] else mechanism_fitting,
        "fit",
        lambda *args: pytest.fail("View change refitted observations"),
    )
    run = calculate_tool(req)["run"]
    assert run["result"]["comparison"] == saved["result"]["comparison"]
    assert run["plot"] != saved["plot"]
    assert "fit" not in req["settings"][c["bank_field"]][c["bank_key"]]


def test_complete_configuration_and_reject_invalid_banks():
    assert set(configuration()["values"]) == set(mechanism_models.SETTINGS) | set(
        mechanism_models.VIEW
    )
    req = request("Arrhenius")
    req["settings"]["mechanism_fits"] = {"Arrhenius|a": {"source": "untrusted", "rows": []}}
    with pytest.raises(ValueError, match="coefficient source"):
        calculate_tool(req)
