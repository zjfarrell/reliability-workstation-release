"""Verify full Life Data fits, view reuse, diagnostics, evidence and reports."""

import base64
import json
from copy import deepcopy
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from test_integration_bridge import request as legacy_request

import analysis
import life_plots
from integration_artifacts import artifact
from integration_bridge import calculate_life
from integration_life import FIT_KEYS, configuration
from life_data import rows_frame
from life_gof import current_test
from models import MODEL_SPECS
from snapshots import unpack


def request() -> dict[str, Any]:
    req: dict[str, Any] = legacy_request()
    req["settings"] = deepcopy(configuration()["values"])
    req["settings"]["models"] = ["Weibull", "Normal", "Exponential"]
    return req


@pytest.mark.parametrize("model", list(MODEL_SPECS))
def test_every_supported_family_can_be_fitted_and_reopened(model):
    req = request()
    req["settings"].update(models=[model], selected=model)
    if model == "Beta":
        req["settings"].update(unit="fraction", mission=0.5)
        for row in req["settings"]["rows"]:
            row["Time"] /= 3000
    run = calculate_life(req)["run"]
    assert model in run["result"]["fits"]
    assert model in unpack(run["result"]).fits
    json.dumps(run, allow_nan=False)


@pytest.mark.parametrize("method", ["MLE", "LS", "RRX", "RRY"])
def test_fit_controls_match_original_and_preserve_evidence(method):
    req = request()
    req["settings"].update(method=method, force_beta=2, normal_sigma=500, confidence=90)
    original = deepcopy(req)
    run = calculate_life(req)["run"]
    expected = analysis.fit_models(
        analysis.validate_data(rows_frame(req["settings"]["rows"])),
        req["settings"]["models"],
        0.9,
        method=method,
        force_beta=2,
        normal_sigma=500,
    )
    assert run["result"]["fits"]["Weibull"]["parameters"]["beta"] == 2
    for name in expected.fits:
        assert run["result"]["fits"][name]["quantiles"]["data"][1][2] == pytest.approx(
            float(expected.fits[name].distribution.quantile(0.5))
        )
    assert run["engineering_evidence"] == req["settings"]["engineering_evidence"]
    assert run["settings"]["confidence"] == 90
    assert req == original
    json.dumps(run, allow_nan=False)


@pytest.fixture(scope="module")
def fitted():
    return calculate_life(request())["run"]


@pytest.mark.parametrize("view", life_plots.PLOT_VIEWS)
def test_every_original_chart_and_percentiles_without_refitting(view, fitted):
    req = request()
    req["cached_result"] = deepcopy(fitted["result"])
    original = deepcopy(req["cached_result"])
    req["settings"].update(
        plot_view=view,
        show_all=True,
        show_km=True,
        show_km_ci=True,
        ci_orientation="Time",
        life_percentiles="1, 5, 20, 80",
        diagnostic_reference="Exponential",
    )
    with patch(
        "integration_life.analysis.fit_models",
        side_effect=AssertionError("A view change must not refit"),
    ):
        run = calculate_life(req)["run"]
    assert len(run["result"]["fits"]["Weibull"]["quantiles"]["data"]) == 4
    view_options = {
        k: run["view"][k]
        for k in [
            "plot_view",
            "show_all",
            "show_points",
            "show_fitted_ci",
            "show_km",
            "show_km_ci",
            "diagnostic_reference",
            "show_components",
            "ci_orientation",
            "histogram_bins",
            "contour_span",
        ]
    }
    expected = analysis.survival_chart(
        unpack(run["result"]),
        "Weibull",
        analysis.validate_data(rows_frame(run["data"])),
        run["view"]["mission"],
        run["settings"]["unit"],
        **view_options,
    )
    assert run["plot"] == json.loads(expected.to_json())
    assert req["cached_result"] == original
    json.dumps(run, allow_nan=False)


def test_gof_is_explicit_reused_for_views_and_preserved_in_original_report():
    req = request()
    s = req["settings"]
    s.update(
        models=["Exponential"],
        selected="Exponential",
        rows=[{"Time": float(t), "Status": "Failed", "Count": 1} for t in np.linspace(0.1, 3, 40)],
        gof_replicates=19,
    )
    initial = calculate_life(req)["run"]
    assert "gof_tests" not in initial["result"]
    req["cached_result"] = initial["result"]
    s["gof_request"] = json.dumps(
        [
            s["selected"],
            *[s[k] for k in FIT_KEYS],
            s["gof_design"],
            s["gof_replicates"],
            s["gof_seed"],
            s["life_percentiles"],
        ]
    )
    tested = calculate_life(req)["run"]
    assert len(tested["result"]["gof_tests"]["data"]) == 2
    assert current_test(tested["view"], "Exponential", tested["fingerprint"])
    req["cached_result"] = tested["result"]
    s["plot_view"] = "Distribution probability"
    with patch(
        "integration_life.life_gof.run_tests",
        side_effect=AssertionError("Do not repeat tests on chart change"),
    ):
        chart = calculate_life(req)["run"]
        pdf = artifact({"runs": [chart], "format": "pdf"})
        assert base64.b64decode(pdf["content"]).startswith(b"%PDF-")
        s["rows"][0]["Time"] = 0.05
        changed = calculate_life(req)["run"]
        assert "gof_tests" not in changed["result"]


@pytest.mark.parametrize(
    "change",
    [
        {"models": []},
        {"force_beta": -1},
        {"show_km": "yes"},
        {"confidence": 100},
        {"engineering_evidence": {"origin": "Fabricated"}},
        {"gof_result": {}},
        {"rows": []},
    ],
)
def test_invalid_settings_cannot_silently_fall_back(change):
    req = request()
    req["settings"].update(change)
    with pytest.raises(ValueError):
        calculate_life(req)
