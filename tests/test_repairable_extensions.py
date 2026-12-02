import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from reliability.Repairable_systems import ROCOF, MCF_parametric, reliability_growth
from scipy.optimize import minimize_scalar
from scipy.stats import chi2
from test_app import (
    analysis_app,
    by_label,
    navigate,
    project_page,
)
from test_repairable import history

from maintenance import SETTINGS, calculate
from maintenance import chart as maintenance_chart
from minimal_repair import POLICY, evaluate, saved_sources, source_from_run
from projects import now
from repairable import analyze, chart, example, predictions
from repairable_methods import METHODS, PLOTS, interarrival_points, mtbf, target_plan, trend_table
from reports import build_report
from snapshots import pack, unpack

FAILURES = [5, 40, 43, 175, 389, 712, 747, 795, 1299, 1478]


def test_bias_correction_nist_and_exact_conditional_interval():
    r = analyze(history([FAILURES + [1500]]), growth_method=METHODS[1])
    m = r.model
    den = np.log(1500 / np.array(FAILURES)).sum()
    assert m["beta"] == pytest.approx(0.4835059794307689, rel=1e-12)
    np.testing.assert_allclose(
        [m["beta_lower"], m["beta_upper"]], chi2.ppf([0.025, 0.975], 20) / (2 * den)
    )
    assert predictions(m, [1500], 0.95)[0][0] == pytest.approx(10)
    assert m["covariance"] is None
    assert not any(t.fill == "tonexty" for t in chart(r).data)
    unequal = analyze(example(), growth_method=METHODS[1])
    assert unequal.model is None and any("common fixed" in n for n in unequal.notices)
    one = analyze(example(), growth_method=METHODS[1], history_scope="S1")
    assert one.model is not None and len(one.systems) == 1


def test_duane_matches_library_and_rejects_pooled_histories():
    old = reliability_growth(times=FAILURES, model="Duane", show_plot=False, print_results=False)
    r = analyze(history([FAILURES + [1500]]), growth_method=METHODS[2])
    assert r.model["beta"] == pytest.approx(1 - old.Alpha)
    assert mtbf(r.model, [FAILURES[-1]], "Cumulative")[0] == pytest.approx(old.DMTBF_C)
    assert mtbf(r.model, [FAILURES[-1]])[0] == pytest.approx(old.DMTBF_I)
    assert r.model["reference"] == 1500 and r.model["covariance"] is None
    pooled = analyze(example(), growth_method=METHODS[2])
    assert pooled.model is None
    short = analyze(history([[2, 4, 10]]), growth_method=METHODS[2])
    assert short.model is None


def test_mcf_nls_matches_upstream_predictions_and_scale():
    h = [[5, 10, 15, 17], [6, 13, 17, 19], [12, 20, 25, 26], [13, 15, 24], [16, 22, 25, 28]]
    upstream = MCF_parametric(data=h, show_plot=False, print_results=False)
    r = analyze(example(), growth_method=METHODS[3])
    m = r.model
    assert m["beta"] == pytest.approx(upstream.beta, rel=2e-5)
    eta = m["reference"] * np.exp(-m["log_mcf"] / m["beta"])
    assert eta == pytest.approx(upstream.alpha, rel=2e-5)
    data = example()
    data.Time *= 1000
    scaled = analyze(data, growth_method=METHODS[3])
    np.testing.assert_allclose(
        predictions(m, [10, 20], 0.95), predictions(scaled.model, [10000, 20000], 0.95), rtol=1e-6
    )


def test_laplace_library_and_correct_exposure_rates():
    r = analyze(history([FAILURES + [1500]]))
    upstream = ROCOF(failure_times=FAILURES, test_end=1500, show_plot=False, print_results=False)
    row = r.trends.iloc[0]
    assert row["Laplace U"] == pytest.approx(upstream.U)
    assert row["HPP rate"] == pytest.approx(10 / 1500)
    np.testing.assert_allclose(
        [row["HPP rate lower"], row["HPP rate upper"]], chi2.ppf([0.025, 0.975], [20, 22]) / 3000
    )
    t = trend_table(history([[1, 2, 10], [7, 20], [30]]), 0.95)
    assert t.iloc[0]["Exposure"] == 60 and t.iloc[0]["HPP rate"] == pytest.approx(3 / 60)
    assert t.iloc[0]["Laplace U"] == pytest.approx(np.sqrt(12 / 3) * (0.1 + 0.2 + 0.35 - 1.5))
    assert t.iloc[-1]["HPP rate"] == 0 and t.iloc[-1]["HPP rate upper"] > 0
    assert pd.isna(t.iloc[-1]["Laplace U"])


def test_mtbf_target_definitions_already_reached_unreachable_and_extrapolation():
    r = analyze(history([FAILURES + [1500]]))
    end = r.model["reference"]
    for kind in ["Instantaneous", "Cumulative"]:
        current = mtbf(r.model, [end], kind)[0]
        plan = target_plan(r, current * 2, kind)
        assert plan["Target age"] > end
        assert mtbf(r.model, [plan["Target age"]], kind)[0] == pytest.approx(current * 2)
        assert plan["Additional operating time"] == pytest.approx(plan["Target age"] - end)
        assert target_plan(r, current * 0.5, kind)["Additional operating time"] == 0
    r.model["beta"] = 1.0
    assert target_plan(r, 1e10)["Target age"] is None
    r.model = None
    assert target_plan(r, 100)["Status"] == "Model unavailable"
    with pytest.raises(ValueError):
        target_plan(r, -1)


def test_gaps_censoring_plot_projection_and_legacy_snapshot():
    data = history([[2, 2, 5, 8], [10]])
    points = interarrival_points(data)
    assert points.Gap.tolist() == [2, 0, 3, 3, 10]
    assert points.Event.tolist() == ["Failure"] * 3 + ["Censored tail"] * 2
    r = analyze(data)
    for view in PLOTS:
        fig = chart(r, plot_view=view, show_hpp=True, target_enabled=True, forecast_multiple=3)
        assert all(len(t.x) == len(t.y) for t in fig.data)
        if view == "Cumulative failures":
            assert max(next(t for t in fig.data if t.name == "Observed MCF").x) == 10
    payload = pack(r)
    for field in ["trends", "events", "method"]:
        payload.pop(field)
    restored = unpack(payload)
    assert restored.method == METHODS[0] and restored.trends.empty
    assert chart(restored)


def minimal_settings(**kw):
    return {**SETTINGS, "maintenance_policy": POLICY, **kw}


@pytest.mark.parametrize(
    "beta,cs,cr", [(2.5, 500.0, 100.0), (2.0, 50.0, 500.0), (1.01, 10.0, 80.0), (8.0, 1000.0, 2.0)]
)
def test_minimal_repair_optimum_and_independent_cost(beta, cs, cr):
    r = calculate(
        minimal_settings(minimal_beta=beta, minimal_scheduled_cost=cs, minimal_repair_cost=cr)
    )
    expected = 1000 * (cs / (cr * (beta - 1))) ** (1 / beta)
    assert r.optimal_interval == pytest.approx(expected)

    def independent(logt):
        return (cs + cr * (np.exp(logt) / 1000) ** beta) / np.exp(logt)

    opt = minimize_scalar(
        independent, bounds=(np.log(expected / 10), np.log(expected * 10)), method="bounded"
    )
    assert np.exp(opt.x) == pytest.approx(expected, rel=1e-5)
    assert r.optimal_rate == pytest.approx(independent(np.log(expected)))
    assert r.run_to_failure_rate is None
    assert r.comparison.iloc[0]["Expected minimal repairs per cycle"] == pytest.approx(
        (750 / 1000) ** beta
    )
    assert r.savings_percent == pytest.approx(100 * (1 - r.optimal_rate / independent(np.log(750))))
    restored = unpack(json.loads(json.dumps(pack(r), allow_nan=False)))
    assert restored.policy == POLICY and maintenance_chart(restored)


@pytest.mark.parametrize("beta,limit", [(1.0, 0.1), (0.7, 0.0)])
def test_minimal_repair_no_finite_optimum(beta, limit):
    r = calculate(minimal_settings(minimal_beta=beta))
    assert r.optimal_interval is None and r.optimal_rate == limit
    assert r.notices and maintenance_chart(r)
    assert evaluate(1e10, 1000, beta, 500, 100)[0] > limit
    json.dumps(pack(r), allow_nan=False)


def growth_run():
    return {
        "id": "growth-fit",
        "analysis_id": "growth",
        "analysis_name": "Machine history",
        "created_at": now(),
        "settings": {"unit": "cycles", "history_scope": "All systems"},
        "data_hash": "abc",
        "result": pack(analyze(example())),
    }


def test_growth_source_pinning_and_lifetime_exclusion():
    run = growth_run()
    source = source_from_run(run)
    m = run["result"]["model"]
    np.testing.assert_allclose(
        (np.array([10, 20]) / source["alpha"]) ** source["beta"], predictions(m, [10, 20], 0.95)[0]
    )
    r = calculate(minimal_settings(minimal_source=source, minimal_unit="cycles"))
    run["result"]["model"]["beta"] = 7
    assert r.beta == source["beta"] and r.beta != 7
    assert list(saved_sources([run])) == ["growth-fit"]
    from maintenance import source_from_run as lifetime_source

    with pytest.raises(ValueError):
        lifetime_source(run)
    with pytest.raises(ValueError):
        calculate(minimal_settings(minimal_source=source))
    run["result"]["workspace"] = "life"
    with pytest.raises(ValueError):
        source_from_run(run)


def test_minimal_report_and_legacy_snapshot_without_recalculation(monkeypatch):
    r = calculate(minimal_settings())
    payload = pack(r)
    monkeypatch.setattr("minimal_repair.calculate", lambda *a: pytest.fail("No refit in report"))
    run = {
        "id": "minimal-plan",
        "created_at": now(),
        "analysis_name": "Pump schedule",
        "dataset_name": "Maintenance specification",
        "settings": minimal_settings(),
        "view": {},
        "data": [],
        "data_hash": "none",
        "notes": "",
        "result": payload,
    }
    _html, pdf = build_report("Minimal repairs", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for word in [
        "Unbounded",
        "Minimal repair cost per failure",
        "Saving vs current interval",
        "as good as old",
    ]:
        assert word in text
    age = pack(calculate(SETTINGS))
    age.pop("policy")
    assert unpack(age).policy == "Age replacement"


def test_ui_methods_target_policy_switch_pinning_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "repairable")
    by_label(app.checkbox, "Plan to an MTBF target").check().run()
    by_label(app.number_input, "Target MTBF").set_value(333.0).run()
    for method in [METHODS[2], METHODS[1], METHODS[3], METHODS[0]]:
        by_label(app.selectbox, "Growth model").set_value(method).run()
        by_label(app.button, "Run analysis →").click().run()
        assert not app.exception and not app.error
        assert by_label(app.number_input, "Target MTBF").value == 333.0
        assert app.session_state.result.method == method
    by_label(app.selectbox, "History scope").set_value("All systems").run()
    by_label(app.button, "Run analysis →").click().run()
    by_label(app.selectbox, "Analysis type").set_value("maintenance").run()
    by_label(app.number_input, "Preventive replacement cost").set_value(222.0).run()
    by_label(app.selectbox, "Maintenance policy").set_value(POLICY).run()
    assert not app.exception and not app.error
    by_label(app.number_input, "Minimal repair cost per failure").set_value(123.0).run()
    source_key = app.session_state.project_doc["analyses"][-1]["repairable_modes"]["repairable"][
        "last_run_id"
    ]
    by_label(app.selectbox, "Model source").set_value(source_key).run()
    pinned = deepcopy(app.session_state.result.source)
    assert pinned and pinned["run_id"] == source_key
    by_label(app.selectbox, "Maintenance policy").set_value("Age replacement").run()
    assert by_label(app.number_input, "Preventive replacement cost").value == 222.0
    by_label(app.selectbox, "Maintenance policy").set_value(POLICY).run()
    assert by_label(app.number_input, "Minimal repair cost per failure").value == 123.0
    assert app.session_state.result.source == pinned
    project_page(app, "Reports")
    by_label(app.button, "Generate report").click().run()
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception and not app.error
    monkeypatch.setattr("maintenance.calculate", lambda *a: pytest.fail("No recompute on reopen"))
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert reopened.session_state.result.source == pinned


def test_constant_duane_is_not_roundoff_improvement():
    r = analyze(history([[5, 10, 15, 17]]), growth_method=METHODS[2])
    assert r.model["beta"] == 1.0
    assert r.model["trend"] == "Constant (point estimate)"
    assert target_plan(r, 20)["Status"] == "Not reachable under fitted trend"
    assert target_plan(r, 5)["Additional operating time"] == 0
