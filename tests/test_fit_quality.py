from copy import deepcopy
from typing import Any

import pandas as pd
import pytest
from test_app import analysis_app, by_label

from fit_quality import assess_fit, ranking_text
from projects import DEFAULT_VIEW


def evidence(p=0.005, pearson=0.005) -> dict[str, Any]:
    view: dict[str, Any] = deepcopy(DEFAULT_VIEW)
    view["gof_design"] = "Common fixed end"
    payload = {
        "replicates": 199,
        "tests": [
            {
                "Test": "Kolmogorov–Smirnov",
                "Bootstrap p-value": p,
                "Statistic": 0.118,
                "Status": "Calibrated",
            },
            {
                "Test": "Pearson chi-squared",
                "Bootstrap p-value": pearson,
                "Statistic": 500,
                "Status": "Calibrated",
            },
        ],
    }
    view["gof_result"] = {
        "model": "Weibull",
        "input_key": "current",
        "payload": payload,
        **{k: view[k] for k in ["gof_design", "gof_replicates", "gof_seed"]},
    }
    return view


def summary(view=None, selected="Weibull", settings=None, data=None):
    if data is None:
        data = pd.DataFrame(
            {
                "Time": [1, 2, 3, 4],
                "Status": ["Failed"] * 3 + ["Censored"],
                "Count": [10, 20, 20, 50],
            }
        )
    comparison = pd.DataFrame(
        {"Model": ["Weibull", "Lognormal"], "BIC": [100.0, 120.0], "AICc": [90.0, 110.0]}
    )
    return assess_fit(
        comparison,
        selected,
        data,
        settings or {"unit": "hours"},
        evidence() if view is None else view,
        "current",
        {"Target time": 4, "B10 life": 1, "Median life": 5},
    )


def test_best_ranked_model_can_still_have_mismatch_and_counted_censoring():
    q = summary()
    assert "Lowest BIC among 2 fitted models: Weibull" in q.ranking
    assert q.test_status == "Evidence of mismatch for Weibull"
    assert q.test_level == "warning"
    assert "11.8 percentage points" in q.test_detail
    assert "not the probability the model is correct" in q.test_detail
    assert "50 of 100 units censored (50.0%)" in q.coverage
    assert any("Median life (5 hours)" in x for x in q.limits)
    assert not any("Target time (" in x for x in q.limits)


@pytest.mark.parametrize("field,value", [("gof_seed", 2), ("gof_replicates", 499)])
def test_changed_test_controls_cannot_reuse_result(field, value):
    view = evidence()
    view[field] = value
    q = summary(view)
    assert "not run for current" in q.test_status and q.test_level == "info"


@pytest.mark.parametrize("field,value", [("input_key", "old"), ("model", "Lognormal")])
def test_changed_model_or_data_cannot_reuse_result(field, value):
    view = evidence()
    view["gof_result"][field] = value
    assert "not run for current" in summary(view).test_status


def test_missing_unsupported_and_unconfirmed_evidence_are_not_a_pass():
    view = evidence()
    view["gof_result"] = None
    assert "not run" in summary(view).test_status
    assert "unavailable" in summary(selected="Weibull mixture").test_status
    view["gof_design"] = "Not specified"
    assert "Confirm a common fixed stopping time" in summary(view).test_detail
    assert "unavailable" in summary(settings={"method": "RRY"}).test_status


@pytest.mark.parametrize(
    "p,status",
    [
        (0.5, "No mismatch detected"),
        (0.05, "near the review threshold"),
        (0.04, "near the review threshold"),
    ],
)
def test_nonrejecting_and_monte_carlo_boundary_language(p, status):
    q = summary(evidence(p, 0.5))
    assert status in q.test_status
    assert "large value does not prove fit" in q.test_detail


def test_secondary_disagreement_does_not_claim_a_primary_rejection():
    q = summary(evidence(0.5, 0.005))
    assert q.test_status == "Goodness-of-fit checks disagree for Weibull"
    assert q.test_level == "warning"


def test_invalid_or_partial_calibration_is_not_a_pass():
    view = evidence(0.5, None)
    q = summary(view)
    assert "secondary Pearson check is unavailable" in q.test_detail
    view["gof_result"]["payload"]["tests"][0]["Status"] = "Failed"
    assert "unavailable" in summary(view).test_status
    view["gof_result"]["payload"]["tests"][0]["Status"] = "Calibrated"
    view["gof_result"]["payload"]["tests"][0]["Bootstrap p-value"] = float("nan")
    assert "unavailable" in summary(view).test_status


def test_ranking_ties_disagreement_non_mle_and_single_candidate():
    table = pd.DataFrame(
        {"Model": ["Weibull", "Lognormal"], "BIC": [100.0, 100.0], "AICc": [90.0, 91.0]}
    )
    assert "Equal lowest BIC" in ranking_text(table, "Weibull", "MLE")
    table.loc[1, ["BIC", "AICc"]] = [110, 80]
    text = ranking_text(table, "Lognormal", "MLE")
    assert "10.00 higher" in text and "AICc instead favours Lognormal" in text
    assert "least-squares" in ranking_text(table, "Weibull", "RRY")
    table.loc[1, "BIC"] = float("inf")
    assert "Only one model" in ranking_text(table, "Weibull", "MLE")


def test_uncensored_sparse_observations_and_finite_extrapolation():
    data = pd.DataFrame({"Time": [1, 2, 3], "Status": "Failed", "Count": 1})
    q = summary(data=data)
    assert "0 of 3 units censored (0.0%)" in q.coverage
    assert any("Fewer than 10" in x for x in q.limits)
    assert any("Target time (4 hours)" in x for x in q.limits)
    assert not any("still running" in x for x in q.limits)


def test_ui_keeps_metric_help_optional_and_diagnostics_available(monkeypatch):
    app = analysis_app(timeout=60)
    assert not any(x.value == "**Fit quality**" for x in app.markdown)
    assert any(x.label == "What do these fit metrics mean?" for x in app.expander)
    assert any("fit percentage or a pass mark" in x.value for x in app.markdown)
    assert not app.exception
    # Use a controlled diagnostic payload to test the presentation, not resimulate.
    payload = evidence()["gof_result"]["payload"]
    payload.update(bins=[], parameters=[1, 0, 100], parameter_order="shape, loc, scale", notes=[])
    monkeypatch.setattr("life_diagnostics_ui.run_tests", lambda *args: payload)
    by_label(app.text_area, "Failure times").set_value("10, 20, 30, 40")
    by_label(app.text_area, "Censored times (optional)").set_value("50, 50")
    by_label(app.button, "Use pasted data").click().run()
    by_label(app.button, "Run analysis →").click().run()
    by_label(app.selectbox, "Censoring design").select("Common fixed end").run()
    by_label(app.button, "Run goodness-of-fit tests").click().run()
    assert not app.exception
    assert app.session_state.p_gof_result["payload"] == payload
    assert not any("Evidence of mismatch for Weibull" in x.value for x in app.warning)
    by_label(app.number_input, "Simulation seed").set_value(1730).run()
    assert not any("Evidence of mismatch" in x.value for x in app.warning)
    assert any("Saved test belongs to different inputs" in x.value for x in app.caption)
