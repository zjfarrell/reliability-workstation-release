"""Seeded regression cases, not a general power or calibration study."""

from copy import deepcopy

import pytest
from stress_samples import clean_weibull, mixed_populations

from analysis import fit_models, validate_data
from fit_quality import assess_fit
from life_data import observation_totals
from life_gof import run_tests
from projects import DEFAULT_SETTINGS, DEFAULT_VIEW, fingerprint, frame_rows


@pytest.mark.slow
@pytest.mark.parametrize("mixed", [False, True], ids=["clean-10000", "mixed-10000"])
def test_large_examples_recover_truth_and_reveal_mismatch(mixed):
    data = validate_data(mixed_populations() if mixed else clean_weibull())
    settings = deepcopy(DEFAULT_SETTINGS)
    if mixed:
        settings["models"].append("Weibull mixture")
    result = fit_models(data, settings["models"])
    assert set(result.fits) == set(settings["models"]) and not result.notices
    assert observation_totals(data) == ((10000, 4633, 5367) if mixed else (10000, 8370, 1630))
    if mixed:
        best = result.fits["Weibull mixture"]
        # Labels are arbitrary: compare the early component, not a label convention.
        components = sorted(
            [
                (best.alpha_1, best.beta_1, best.proportion_1),
                (best.alpha_2, best.beta_2, 1 - best.proportion_1),
            ]
        )
        assert components[0][0] == pytest.approx(900, rel=0.1)
        assert components[0][2] == pytest.approx(0.35, abs=0.03)
        assert result.comparison.iloc[0].Model == "Weibull mixture"
        assert result.comparison.iloc[1]["Δ BIC"] > 100
    else:
        best = result.fits["Weibull"]
        assert best.alpha == pytest.approx(5000, rel=0.03)
        assert best.beta == pytest.approx(1.8, rel=0.03)
        assert result.comparison.iloc[0].Model == "Weibull"
    key = fingerprint(frame_rows(data), settings)
    payload = run_tests("Weibull", data, settings, "Common fixed end", 199, 20261006)
    view = {**DEFAULT_VIEW, "gof_design": "Common fixed end", "gof_seed": 20261006}
    view["gof_result"] = {
        "model": "Weibull",
        "input_key": key,
        "payload": payload,
        **{k: view[k] for k in ["gof_design", "gof_replicates", "gof_seed"]},
    }
    quality = assess_fit(result.comparison, "Weibull", data, settings, view, key, {})
    if mixed:
        assert all(t["Bootstrap p-value"] == 0.005 for t in payload["tests"])
        assert quality.test_status == "Evidence of mismatch for Weibull"
    else:
        assert quality.test_status == "No mismatch detected by the primary check for Weibull"
