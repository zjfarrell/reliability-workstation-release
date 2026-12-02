import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.integrate import quad
from scipy.optimize import minimize_scalar
from scipy.special import gamma
from test_app import (
    analysis_app,
    by_label,
    navigate,
    project_page,
)

from maintenance import SETTINGS, VIEW, calculate, chart, evaluate, saved_sources, source_from_run
from projects import (
    ProjectStore,
    change_repairable_mode,
    import_project_archive,
    new_project,
    now,
    workspace_group,
)
from repairable import example
from reports import build_report
from snapshots import pack, unpack


def test_published_example_and_independent_quadrature_minimum():
    r = calculate({**SETTINGS, "preventive_cost": 1.0, "corrective_cost": 5.0})
    # Upstream's published 493.19 is its grid approximation, not the exact optimum.
    assert r.optimal_interval == pytest.approx(493.19, abs=0.2)

    def independent(t):
        sf = np.exp(-((t / 1000) ** 2.5))
        return (sf + 5 * (1 - sf)) / quad(
            lambda u: np.exp(-((u / 1000) ** 2.5)), 0, t, epsabs=1e-10
        )[0]

    opt = minimize_scalar(independent, bounds=(50, 2000), method="bounded")
    assert r.optimal_interval == pytest.approx(opt.x, rel=1e-6)
    assert r.optimal_rate == pytest.approx(independent(opt.x), rel=1e-10)
    assert r.run_to_failure_rate == pytest.approx(5 / (1000 * gamma(1.4)))
    assert r.savings_percent == pytest.approx(38.56509486446)
    for factor in [0.99, 1.01]:
        assert independent(r.optimal_interval * factor) > r.optimal_rate


@pytest.mark.parametrize("beta", [0.1, 0.7, 1.0, 1.1, 2.5, 20.0, 100.0])
def test_renewal_cycle_metrics_match_integrals(beta):
    r = calculate({**SETTINGS, "beta": beta})
    t = SETTINGS["current_interval"]
    s = np.exp(-((t / r.alpha) ** beta))
    expected = quad(lambda x: np.exp(-((x / r.alpha) ** beta)), 0, t, epsabs=1e-8)[0]
    row = r.comparison.iloc[0]
    assert row["Expected operating cycle"] == pytest.approx(expected, rel=1e-8)
    assert row["Preventive replacements (%)"] == pytest.approx(s * 100)
    assert row["Failure replacements (%)"] == pytest.approx((1 - s) * 100)
    assert row["Cost per hours"] == pytest.approx(
        (r.preventive_cost * s + r.corrective_cost * (1 - s)) / expected
    )
    assert np.isfinite(r.curve.iloc[:, 1]).all()


@pytest.mark.parametrize(
    "beta,cp,cf", [(0.7, 100, 500), (1.0, 100, 500), (2.0, 500, 500), (2.0, 600, 500)]
)
def test_run_to_failure_when_preventive_policy_not_economic(beta, cp, cf):
    r = calculate({**SETTINGS, "beta": beta, "preventive_cost": cp, "corrective_cost": cf})
    assert r.optimal_interval is None and r.savings_percent == 0
    assert r.optimal_rate == r.run_to_failure_rate
    rates = evaluate(np.geomspace(0.001, 1e8, 300), r.alpha, beta, cp, cf)[0]
    assert np.min(rates) >= r.run_to_failure_rate * (1 - 1e-12)
    assert len(chart(r).data) == 3
    json.dumps(pack(r), allow_nan=False)


def test_cost_and_time_scaling_and_tail_stability():
    a = calculate(SETTINGS)
    b = calculate({**SETTINGS, "alpha": 24000.0, "current_interval": 18000.0, "unit": "days"})
    assert b.optimal_interval == pytest.approx(a.optimal_interval * 24)
    assert b.optimal_rate == pytest.approx(a.optimal_rate / 24)
    c = calculate({**SETTINGS, "preventive_cost": 1000.0, "corrective_cost": 5000.0})
    assert c.optimal_interval == pytest.approx(a.optimal_interval)
    assert c.optimal_rate == pytest.approx(a.optimal_rate * 10)
    for beta in [1.001, 2.5, 100.0]:
        r = calculate({**SETTINGS, "beta": beta, "preventive_cost": 1e-9, "corrective_cost": 1e15})
        assert np.isfinite(r.optimal_interval) and r.optimal_interval > 0
        assert np.isfinite(r.curve.iloc[:, 1]).all()
    # Small age/high shape must retain E[min(L,T)] ~ T rather than underflow to zero.
    rate, mean, _sf, _cdf = evaluate(1e-9, 1e15, 100, 100, 500)
    assert mean == pytest.approx(1e-9) and rate == pytest.approx(1e11)


@pytest.mark.parametrize(
    "field,value",
    [
        ("alpha", 0),
        ("beta", 0),
        ("beta", np.nan),
        ("preventive_cost", -1),
        ("corrective_cost", np.inf),
        ("current_interval", 0),
        ("alpha", True),
        ("currency", ""),
    ],
)
def test_invalid_inputs(field, value):
    with pytest.raises(ValueError):
        calculate({**SETTINGS, field: value})


def life_run():
    return {
        "id": "saved-fit",
        "analysis_id": "a",
        "analysis_name": "Bearing life",
        "created_at": now(),
        "settings": {"unit": "cycles"},
        "data_hash": "abc",
        "result": {"fits": {"Weibull": {"parameters": {"alpha": 12000.0, "beta": 3.0}}}},
    }


def test_saved_fit_pinning_and_rejection_of_growth_shape():
    run = life_run()
    source = source_from_run(run)
    assert list(saved_sources([run])) == ["saved-fit"]
    run["result"]["fits"]["Weibull"]["parameters"]["beta"] = 5.0
    assert source["beta"] == 3.0
    r = calculate({**SETTINGS, "unit": "cycles", "maintenance_source": source})
    assert r.alpha == 12000 and r.beta == 3 and r.source == source
    with pytest.raises(ValueError, match="original time unit"):
        calculate({**SETTINGS, "maintenance_source": source})
    bad = life_run()
    bad["result"]["workspace"] = "repairable"
    with pytest.raises(ValueError, match="Life Data"):
        source_from_run(bad)
    bad = life_run()
    bad["result"]["fits"]["Weibull"]["parameters"]["gamma"] = 10
    with pytest.raises(ValueError, match="threshold"):
        source_from_run(bad)


def test_modes_preserve_data_settings_and_last_runs():
    doc = new_project("Maintenance", example(), "repairable")
    a = doc["analyses"][0]
    original = deepcopy(a)
    history = deepcopy(doc["datasets"][0])
    change_repairable_mode(doc, a, "maintenance")
    assert workspace_group(a["workspace"]) == "repairable"
    assert a["settings"] == SETTINGS and a["dataset_id"] != original["dataset_id"]
    a["settings"]["preventive_cost"] = 125.0
    a["last_run_id"] = "maintenance-result"
    change_repairable_mode(doc, a, "repairable")
    assert a["settings"] == original["settings"] and a["dataset_id"] == original["dataset_id"]
    assert doc["datasets"][0] == history
    change_repairable_mode(doc, a, "maintenance")
    assert a["settings"]["preventive_cost"] == 125 and a["last_run_id"] == "maintenance-result"


def test_snapshot_and_report_without_reoptimizing(monkeypatch):
    r = calculate(SETTINGS)
    payload = json.loads(json.dumps(pack(r), allow_nan=False))
    restored = unpack(payload)
    pd.testing.assert_frame_equal(r.comparison, restored.comparison, check_dtype=False)
    assert restored.optimal_interval == r.optimal_interval
    monkeypatch.setattr(
        "maintenance.optimum", lambda *a: pytest.fail("Reports must use saved results")
    )
    run = {
        "id": "maintenance-test",
        "created_at": now(),
        "analysis_name": "Bearing replacement",
        "dataset_name": "Maintenance specification",
        "settings": SETTINGS,
        "view": VIEW,
        "data": [],
        "data_hash": "empty",
        "notes": "",
        "result": payload,
    }
    _html, pdf = build_report("Maintenance", [run], include_data=True)
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for word in [
        "Age replacement",
        "Policy comparison",
        "Run to failure",
        "Preventive replacement cost",
    ]:
        assert word in text
    assert "Source data" not in text and "Kaplan" not in text


def test_ui_saved_source_modes_persistence_reports_and_restoration(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "repairable")
    history = deepcopy(app.session_state.data)
    by_label(app.selectbox, "Analysis type").set_value("maintenance").run()
    assert not app.exception and not app.error and len(app.metric) == 3
    assert app.session_state.result.optimal_interval == pytest.approx(493.0469576)
    by_label(app.number_input, "Preventive replacement cost").set_value(200.0).run()
    assert app.session_state.result.preventive_cost == 200
    by_label(app.number_input, "Weibull shape (β)").set_value(0.8).run()
    assert app.metric[0].value == "Run to failure"
    by_label(app.selectbox, "Analysis type").set_value("repairable").run()
    pd.testing.assert_frame_equal(history, app.session_state.data)
    by_label(app.selectbox, "Analysis type").set_value("maintenance").run()
    assert by_label(app.number_input, "Preventive replacement cost").value == 200
    source_selector = by_label(app.selectbox, "Model source")
    # The initial Life Data run supplies a compatible Weibull fit.
    source_key = next(
        k for k in app.session_state.project_doc["analyses"] if k["workspace"] == "life"
    )["last_run_id"]
    source_selector.set_value(source_key).run()
    assert not app.exception and not app.error
    assert app.session_state.result.source["run_id"] == source_key
    pinned = deepcopy(app.session_state.result.source)
    project_page(app, "Reports")
    by_label(app.button, "Generate report").click().run()
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception and not app.error
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    run_id = next(a for a in doc["analyses"] if a["workspace"] == "maintenance")["last_run_id"]
    archive = ProjectStore(import_project_archive(store.export()))
    assert archive.get_run(run_id) == store.get_run(run_id)
    by_label(app.selectbox, "Analysis type").set_value("repairable").run()
    project_page(app, "Reports")
    by_label(app.selectbox, "Completed run").set_value(run_id).run()
    by_label(app.button, "Restore run inputs").click().run()
    assert not app.exception and app.session_state.result.source == pinned
    monkeypatch.setattr(
        "maintenance.calculate", lambda *a: pytest.fail("Reopening uses saved result")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.error and not reopened.exception and len(reopened.metric) == 3
