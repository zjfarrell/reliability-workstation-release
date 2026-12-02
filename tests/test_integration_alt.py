"""ALT port preserves all relationships, stress modes and view-only exploration."""

import json
from copy import deepcopy
from unittest.mock import patch

import pytest
from test_integration_bridge import request as life_request

import alt
import alt_plots
from estimates import parse_percentiles
from integration_alt import configuration, evaluate
from integration_bridge import calculate_tool
from snapshots import pack, table, unpack


def request(dual=False):
    config = configuration()
    settings = deepcopy(config["values"])
    if dual:
        settings.update(config["dual_defaults"], dual=True, rows=config["dual_example"])
    settings["models"] = [settings["models"][0]]
    return {**life_request(), "tool": "alt", "settings": settings, "dependencies": {}}


@pytest.mark.parametrize("dual", [False, True])
@pytest.mark.parametrize("family", alt.FAMILIES)
@pytest.mark.parametrize("relationship_index", range(3))
def test_all_alt_model_families_and_stress_relationships(dual, family, relationship_index):
    req = request(dual)
    relationships = alt.DUAL_RELATIONSHIPS if dual else alt.RELATIONSHIPS
    selected = family + " / " + relationships[relationship_index]
    req["settings"].update(models=[selected], selected=selected)
    run = calculate_tool(req)["run"]
    result = unpack(run["result"])
    assert selected in result.fits
    assert run["settings"]["models"] == [selected]
    assert run["view"]["selected"] == selected
    use = alt.use_condition(result, run["view"])
    expected = alt.prediction_table(
        result.fits[selected],
        use,
        result.confidence,
        parse_percentiles(run["view"]["life_percentiles"]),
    )
    assert run["result"]["life_estimates"] == table(expected)
    json.dumps(run, allow_nan=False)


@pytest.mark.parametrize("dual", [False, True])
def test_view_changes_reuse_frozen_fit_and_match_original_charts(dual):
    req = request(dual)
    _, packed, _, _ = evaluate(req)
    cached = deepcopy(packed)
    req["cached_result"] = cached
    req["settings"].update(
        show_km=True, show_km_ci=True, life_percentiles="1, 5, 20, 80", use_stress=40
    )
    with patch("integration_alt.alt.fit_alt", side_effect=AssertionError("View must not refit")):
        for plot in alt.DUAL_VIEWS if dual else alt.ALT_VIEWS:
            req["settings"]["plot_view"] = plot
            settings, result, _, chart = evaluate(req)
            fit = unpack(packed)
            data = alt.validate_alt_data(
                __import__("pandas").DataFrame(settings["rows"]),
                settings["stress_unit"],
                settings["stress_unit2"] if dual else None,
            )
            view = {key: settings[key] for key in (alt.DUAL_VIEW if dual else alt.ALT_VIEW)}
            assert chart == json.loads(
                alt_plots.alt_chart(fit, settings["selected"], data, settings, view).to_json()
            )
            assert result["fits"] == pack(fit)["fits"]
    assert cached == packed


def test_multiple_models_old_snapshots_and_invalid_inputs():
    req = request()
    req["settings"]["models"] = ["Weibull / Exponential", "Lognormal / Exponential"]
    run = calculate_tool(req)["run"]
    assert set(run["result"]["fits"]) == set(req["settings"]["models"])
    legacy = request()
    legacy["settings"] = {"model": "Weibull / Exponential", "rows": legacy["settings"]["rows"]}
    assert calculate_tool(legacy)["run"]["view"]["selected"] == "Weibull / Exponential"
    for change in [
        {"models": []},
        {"models": ["Not a model"]},
        {"stress_type": "Humidity"},
        {"rows": []},
        {"mission": -1},
    ]:
        invalid = deepcopy(req)
        invalid["settings"].update(change)
        with pytest.raises(ValueError):
            evaluate(invalid)
