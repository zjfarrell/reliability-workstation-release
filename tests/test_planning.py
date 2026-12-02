import io
import json
import math

import numpy as np
import pytest
from pypdf import PdfReader
from reliability.Reliability_testing import one_sample_proportion, sample_size_no_failures
from scipy.stats import beta
from test_app import (
    analysis_app,
    by_label,
    navigate,
    project_page,
)

from planning import (
    PLAN_SETTINGS,
    calculate_plan,
    lower_reliability,
    plan_chart,
    required_units,
)
from projects import ProjectStore, import_project_archive
from reports import build_report
from snapshots import pack, unpack


@pytest.mark.parametrize(
    "r,c,f,expected",
    [
        (0.9, 0.9, 0, 22),
        (0.9, 0.9, 1, 38),
        (0.9, 0.9, 2, 52),
        (0.95, 0.9, 0, 45),
        (0.999, 0.95, 0, 2995),
    ],
)
def test_minimum_sample_size_known_results_and_independent_beta_bound(r, c, f, expected):
    n = required_units(r, c, f)
    assert n == expected
    assert beta.ppf(1 - c, n - f, f + 1) >= r
    assert beta.ppf(1 - c, n - 1 - f, f + 1) < r
    if f == 0:
        assert n == sample_size_no_failures(r, CI=c, print_results=False)


def test_boundary_sample_size_and_enumerated_binomial_probability():
    assert required_units(0.5, 0.75, 0) == 2
    for f in range(4):
        n = required_units(0.8, 0.9, f)
        exact_tail = sum(math.comb(n, k) * 0.2**k * 0.8 ** (n - k) for k in range(f + 1))
        previous_tail = sum(math.comb(n - 1, k) * 0.2**k * 0.8 ** (n - 1 - k) for k in range(f + 1))
        assert exact_tail <= 0.1 < previous_tail


@pytest.mark.parametrize("n,f,c", [(20, 2, 0.9), (45, 0, 0.9), (10, 10, 0.95), (100, 5, 0.95)])
def test_one_sided_evaluation_matches_upstream_interval_convention(n, f, c):
    # Upstream uses two-sided bounds except at all-pass/all-fail endpoints.
    upstream_ci = c if f in {0, n} else 2 * c - 1
    expected, _ = one_sample_proportion(
        trials=n, successes=n - f, CI=upstream_ci, print_results=False
    )
    assert lower_reliability(n, f, c) == pytest.approx(expected)
    result = calculate_plan(
        {
            **PLAN_SETTINGS,
            "mode": "Evaluate a test",
            "sample_size": n,
            "observed_failures": f,
            "confidence": c * 100,
        }
    )
    assert result.demonstrated == (result.lower_bound >= 0.95)


@pytest.mark.parametrize(
    "settings",
    [
        {"reliability": 100},
        {"reliability": 0},
        {"confidence": 100},
        {"confidence": 49},
        {"allowed_failures": -1},
        {"allowed_failures": 1.5},
        {"allowed_failures": True},
        {"mode": "Evaluate a test", "sample_size": 0},
        {"mode": "Evaluate a test", "sample_size": 10, "observed_failures": 11},
        {"mission": 0},
        {"conditions": ""},
        {"criterion": " "},
    ],
)
def test_invalid_plan_has_no_result(settings):
    with pytest.raises(ValueError):
        calculate_plan({**PLAN_SETTINGS, **settings})


def test_large_plan_guard_snapshot_and_curve():
    with pytest.raises(ValueError, match="more than"):
        required_units(0.99999999, 0.9999, 0)
    result = calculate_plan(PLAN_SETTINGS)
    restored = unpack(json.loads(json.dumps(pack(result), allow_nan=False)))
    assert restored.units == 45 and restored.failures == 0
    assert restored.lower_bound == result.lower_bound
    curve = plan_chart(restored)
    x = np.asarray(curve.data[0].x)
    np.testing.assert_allclose(curve.data[0].y, x**45, rtol=1e-12)
    assert curve.data[1].y[0] == pytest.approx(0.95**45)
    rare = calculate_plan({**PLAN_SETTINGS, "reliability": 99.9999})
    ticks = plan_chart(rare).layout.xaxis.ticktext
    assert len(set(ticks)) == len(ticks)
    assert rare.comparison.set_index("Measure").loc["Target reliability (%)", "Value"] == "99.9999"


def test_workspace_autosave_restore_export_and_mixed_reports(monkeypatch):
    app = analysis_app(timeout=90)
    life_metrics = [m.value for m in app.metric]
    navigate(app, "planning")
    assert not app.exception and not app.error
    assert [m.value for m in app.metric][:2] == ["45", "0"]
    by_label(app.number_input, "Allowed failures").set_value(1).run()
    by_label(app.number_input, "Operating life").set_value(2000.0).run()
    by_label(app.text_input, "Test conditions").set_value("Rated voltage and load").run()
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    plan = doc["analyses"][-1]
    planned = store.get_run(plan["last_run_id"])
    assert planned["workspace"] == "planning" and planned["data"] == []
    assert planned["settings"]["mission"] == 2000.0
    by_label(app.selectbox, "Task").set_value("Evaluate a test").run()
    by_label(app.number_input, "Units tested").set_value(45).run()
    by_label(app.number_input, "Observed failures").set_value(1).run()
    assert app.warning and not app.error
    by_label(app.number_input, "Observed failures").set_value(0).run()
    assert app.success and "Target demonstrated" in app.success[0].value
    doc, _, _ = store.load()
    evaluated = store.get_run(doc["analyses"][-1]["last_run_id"])
    html, pdf = build_report(
        doc["name"],
        [store.get_run(doc["analyses"][0]["last_run_id"]), planned, evaluated],
        include_data=True,
    )
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    assert "Fixed-sample, exact binomial calculation" in text
    assert "Target demonstrated" in text and "Rated voltage and load" in text
    assert b"one-sided" in html
    restored = ProjectStore(import_project_archive(store.export()))
    assert restored.get_run(planned["id"]) == planned
    monkeypatch.setattr(
        "planning_ui.calculate_plan",
        lambda *a, **k: pytest.fail("Saved plans must reopen without recalculating"),
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and reopened.success
    navigate(reopened, "life")
    assert [m.value for m in reopened.metric] == life_metrics
    navigate(reopened, "planning")
    assert not reopened.exception and not reopened.error
    project_page(reopened, "Reports")
    by_label(reopened.selectbox, "Completed run").set_value(planned["id"]).run()
    by_label(reopened.button, "Restore run inputs").click().run()
    assert not reopened.exception and not reopened.error
    assert by_label(reopened.selectbox, "Task").value == "Plan a test"
    assert by_label(reopened.number_input, "Allowed failures").value == 1
    assert by_label(reopened.number_input, "Operating life").value == 2000.0


def test_invalid_evaluation_persists_draft_and_keeps_last_valid_run():
    app = analysis_app(timeout=90)
    navigate(app, "planning")
    by_label(app.selectbox, "Task").set_value("Evaluate a test").run()
    before = app.session_state.project_doc["analyses"][-1]["last_run_id"]
    by_label(app.number_input, "Observed failures").set_value(46).run()
    assert not app.exception and app.error and not app.metric
    doc, _, _ = ProjectStore(app.session_state.project_path).load()
    assert doc["analyses"][-1]["settings"]["observed_failures"] == 46
    assert doc["analyses"][-1]["last_run_id"] == before
    by_label(app.selectbox, "Task").set_value("Plan a test").run()
    assert not app.error and app.metric
    by_label(app.selectbox, "Task").set_value("Evaluate a test").run()
    assert by_label(app.number_input, "Observed failures").value == 46
    assert app.error and not app.metric
