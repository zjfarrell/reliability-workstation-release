"""Closed-form reliability contrasts, independent designs and immutable review records."""

import io
import json
from copy import deepcopy
from typing import Any

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.stats import norm
from test_app import analysis_app, by_label, open_project_analysis
from test_system_reliability import prepared_app
from test_system_uncertainty import source, tree

import system_comparison as comparison
import system_reliability as system
from organization import create_system, empty_project
from projects import ProjectStore, import_project_archive
from snapshots import pack, unpack
from system_uncertainty import reliability_difference


def inputs() -> list[dict[str, Any]]:
    src = source()
    return [
        {"id": "baseline", "name": "Single", "revision": "A", "tree": tree(src)},
        {
            "id": "redundant",
            "name": "Redundant",
            "revision": "B",
            "tree": tree(src, src, kind="parallel"),
        },
    ]


def settings(**changes):
    return {
        "baseline": "baseline",
        "unit": "hours",
        "mission": 100.0,
        "horizon": 2000.0,
        "confidence": 95.0,
        **changes,
    }


@pytest.mark.validation
def test_parallel_improvement_and_shared_fit_difference_closed_form():
    result = comparison.calculate(inputs(), settings())
    p = np.exp(-0.1)
    expected = 2 * p - p**2
    delta = p * (1 - p)
    # d[R_parallel - R_single]/d lambda = -t*p*(1-2*p).
    se = abs(-100 * p * (1 - 2 * p)) * 0.0001
    actual = result.differences["redundant"]
    assert result.designs[1]["result"].reliability == pytest.approx(expected)
    assert actual["difference"] == pytest.approx(delta)
    assert actual["standard_error"] == pytest.approx(se)
    assert actual["lower"] == pytest.approx(delta - norm.ppf(0.975) * se)
    assert result.comparison.iloc[1]["Change (pp)"] == pytest.approx(delta * 100)
    assert result.comparison.Parts.tolist() == [1, 2]
    assert result.comparison.iloc[1]["B10 life"] > result.comparison.iloc[0]["B10 life"]


@pytest.mark.validation
def test_identical_designs_cancel_uncertainty_but_independent_data_do_not():
    t = 100.0
    baseline = tree(source())
    same = deepcopy(baseline)
    same["children"][0]["source"]["run_id"] = "saved-again"
    result = reliability_difference(baseline, same, "hours", t, 0.95)
    assert result["status"] == "available"
    assert result["standard_error"] == result["lower"] == result["upper"] == 0
    separate = reliability_difference(baseline, tree(source(identity="new-data")), "hours", t, 0.95)
    assert separate["difference"] == 0
    assert separate["standard_error"] == pytest.approx(np.sqrt(2) * t * np.exp(-0.1) * 0.0001)
    assert separate["lower"] < 0 < separate["upper"]


def test_overlapping_different_fits_disable_only_difference_interval():
    designs = inputs()
    alt = source(parameters={"Lambda": 0.002, "Lambda_SE": 0.0002})
    designs[1]["tree"] = tree(alt)
    result = comparison.calculate(designs, settings())
    assert all(d["result"].uncertainty["status"] == "available" for d in result.designs)
    assert result.differences["redundant"]["status"] == "unavailable"
    assert "joint covariance" in result.differences["redundant"]["issues"][0]
    assert pd.isna(result.comparison.iloc[1]["Change lower (pp)"])
    assert result.comparison.iloc[1]["Change (pp)"] < 0


def test_units_confidence_and_baseline_reversal():
    base = comparison.calculate(inputs(), settings())
    days = comparison.calculate(
        inputs(), settings(unit="days", mission=100 / 24, horizon=2000 / 24)
    )
    np.testing.assert_allclose(
        base.comparison["Reliability (%)"], days.comparison["Reliability (%)"]
    )
    np.testing.assert_allclose(base.comparison["B10 life"], days.comparison["B10 life"] * 24)
    assert days.differences["redundant"]["standard_error"] == pytest.approx(
        base.differences["redundant"]["standard_error"]
    )
    reversed_result = comparison.calculate(
        inputs(), settings(baseline="redundant", confidence=90.0)
    )
    contrast = reversed_result.differences["baseline"]
    assert contrast["difference"] == pytest.approx(-base.differences["redundant"]["difference"])
    assert (
        contrast["upper"] - contrast["lower"]
        < base.differences["redundant"]["upper"] - base.differences["redundant"]["lower"]
    )


@pytest.mark.parametrize(
    "change,match",
    [
        ({"baseline": "missing"}, "baseline"),
        ({"unit": "cycles"}, "Single"),
        ({"confidence": 100}, "Confidence"),
        ({"mission": 0}, "positive"),
        ({"horizon": float("inf")}, "finite"),
    ],
)
def test_invalid_comparison_inputs(change, match):
    with pytest.raises(ValueError, match=match):
        comparison.calculate(inputs(), settings(**change))


@pytest.mark.parametrize(
    "designs", [[], inputs()[:1], inputs() * 2, inputs() + inputs() + inputs()]
)
def test_design_selection_limits(designs):
    with pytest.raises(ValueError, match="two to four"):
        comparison.calculate(designs, settings())


def test_missing_covariance_retains_comparison_point_estimates_and_reports():
    designs = inputs()
    del designs[1]["tree"]["children"][0]["source"]["payload"]["fits"]["Exponential"]["parameters"][
        "Lambda_SE"
    ]
    result = comparison.calculate(designs, settings())
    assert result.differences["redundant"]["status"] == "unavailable"
    assert np.isfinite(result.comparison["Reliability (%)"]).all()
    assert "unavailable" in str(result.designs[1]["result"].uncertainty)


def test_snapshot_reopening_charts_csv_and_reports_do_not_recalculate(monkeypatch):
    from reports import build_report

    result = comparison.calculate(inputs(), settings())
    saved = json.loads(json.dumps(pack(result), allow_nan=False))
    monkeypatch.setattr(system, "calculate", lambda *a, **k: pytest.fail("Unexpected calculation"))
    restored = unpack(saved)
    pd.testing.assert_frame_equal(
        restored.comparison, result.comparison, check_dtype=False, atol=1e-12
    )
    assert restored.differences == result.differences
    for view in ["Survival", "Failure probability (CDF)"]:
        figure = comparison.chart(restored, view)
        assert len(figure.data) == 6
        assert len([t for t in figure.data if t.showlegend]) == 2
        assert len(comparison.chart(restored, view, False).data) == 2
    assert comparison.curve_data(restored).Design_ID.nunique() == 2
    run = {
        "id": "test-comparison",
        "analysis_id": "test",
        "created_at": "2026-10-04",
        "analysis_name": "Design comparison",
        "settings": settings(),
        "view": {"selected": "System design comparison"},
        "notes": "",
        "data": [],
        "result": saved,
    }
    html, pdf = build_report("Design review", [run], include_data=True)
    assert b"Change from baseline" in html and b"Pinned part models" in html
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Redundant" in text and "Shared operating age" in text


def test_copy_design_keeps_pinned_models_and_separate_draft():
    doc = empty_project("Test")
    owner = create_system(doc, "Single")
    original = doc["analyses"][0]
    original["settings"]["tree"] = inputs()[0]["tree"]
    original["last_run_id"] = "old"
    copied = comparison.copy_design(doc, original["id"], "Alternative")
    assert len(doc["systems"]) == 1
    assert len(copied["systems"]) == 2
    alternative = copied["analyses"][-1]
    assert alternative["last_run_id"] is None
    assert alternative["system_id"] != owner["id"]
    assert (
        alternative["settings"]["tree"]["children"][0]["source"]
        == original["settings"]["tree"]["children"][0]["source"]
    )
    assert alternative["settings"]["tree"]["id"] != original["settings"]["tree"]["id"]
    alternative["settings"]["tree"]["children"].clear()
    assert doc["analyses"][0]["settings"]["tree"]["children"]
    with pytest.raises(ValueError, match="different design name"):
        comparison.copy_design(doc, original["id"], " single ")
    with pytest.raises(ValueError, match="name"):
        comparison.copy_design(doc, original["id"], " ")
    with pytest.raises(ValueError, match="no longer"):
        comparison.design_inputs(doc, ["removed"])


def test_ui_copy_compare_save_stale_reopen_archive_and_report(monkeypatch):
    app = prepared_app()
    by_label(app.button, "Add instance").click().run()
    by_label(app.button, "Calculate system").click().run()
    baseline = app.session_state.project_doc["active_analysis"]
    original_run = app.session_state.project_doc["analyses"][-1]["last_run_id"]
    by_label(app.text_input, "New design name").set_value("Redundant bearing")
    by_label(app.button, "Copy this design").click().run()
    assert not app.exception
    copied = app.session_state.project_doc["active_analysis"]
    by_label(app.button, "Add instance").click().run()
    by_label(app.selectbox, "Connection").set_value("parallel")
    by_label(app.button, "Apply block changes").click().run()
    by_label(app.selectbox, "Baseline design").set_value(baseline).run()
    by_label(app.button, "Compare designs").click().run()
    assert not app.exception and not app.error
    doc = app.session_state.project_doc
    a = next(a for a in doc["analyses"] if a["id"] == copied)
    run_id = a["comparison_run_id"]
    assert next(a for a in doc["analyses"] if a["id"] == baseline)["last_run_id"] == original_run
    assert a["last_run_id"] is None
    store = ProjectStore(app.session_state.project_path)
    run = store.get_run(run_id)
    assert run["result"]["workspace"] == "system_comparison"
    from report_builder import report_context

    trace = report_context(doc, [run], store.runs())[run_id]
    assert not trace["notices"]
    assert any(row["Relationship"] == "Pinned model" for row in trace["trace"])
    by_label(app.number_input, "Compare at operating life").set_value(500.0).run()
    assert any("Showing the saved comparison" in x.value for x in app.info)
    monkeypatch.setattr(comparison, "calculate", lambda *a, **k: pytest.fail("Unexpected compare"))
    reopened = analysis_app(timeout=60)
    assert not reopened.exception
    assert any(x.value == "Saved design comparison" for x in reopened.subheader)
    assert store.get_run(run_id) == run
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run_id) == run
    # Design edits invalidate the comparison but never rewrite the saved trees.
    by_label(reopened.button, "Add instance").click().run()
    assert any("Showing the saved comparison" in x.value for x in reopened.info)
    changed = report_context(reopened.session_state.project_doc, [run], store.runs())[run_id]
    assert any("Designs changed" in n for n in changed["notices"])
    by_label(reopened.button, "Create comparison report").click().run()
    assert not reopened.exception
    assert run_id in by_label(reopened.multiselect, "Saved analyses").value
    open_project_analysis(reopened, baseline)
    assert not reopened.exception
