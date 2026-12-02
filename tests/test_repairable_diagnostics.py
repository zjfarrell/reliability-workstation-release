import io
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, navigate
from test_repairable import history

from projects import ProjectStore, now
from repairable import SETTINGS, VIEW, analyze, chart
from repairable_diagnostics import VIEWS, cumulative, tables
from reports import build_report
from snapshots import pack, unpack


def fixture_result():
    r = analyze(history([[2, 4, 8], [10]]))
    r.model = {
        "reference": 10.0,
        "log_mcf": np.log(4.0),
        "beta": 2.0,
        "covariance": None,
        "beta_lower": None,
        "beta_upper": None,
        "trend": "Worsening (point estimate)",
    }
    return r


def test_rescaling_counts_tail_and_zero_failure_history():
    r = fixture_result()
    counts, events, notices = tables(r)
    np.testing.assert_allclose(counts["Fitted failures"], [2.56, 4])
    np.testing.assert_allclose(counts["Count residual"], [-0.56, -4])
    np.testing.assert_allclose(counts["Pearson residual"], [-0.35, -2])
    np.testing.assert_allclose(events["Rescaled gap"], [0.16, 0.48, 1.92, 4.0])
    np.testing.assert_allclose(
        events["Conditional event position"].dropna().astype(float), [0.0625, 0.25]
    )
    np.testing.assert_allclose(events["Empirical position"].dropna().astype(float), [0.25, 0.75])
    assert events.Event.tolist() == ["Failure", "Failure", "Censored tail", "Censored tail"]
    assert any("Zero-failure" in n for n in notices)
    for name, g in events.groupby("System"):
        assert g["Rescaled gap"].sum() == pytest.approx(
            counts.set_index("System").loc[name, "Fitted failures"]
        )


def test_diagnostics_scale_invariance_and_scope_rank_recalculation():
    r = fixture_result()
    counts, events, _ = tables(r)
    scaled = deepcopy(r)
    scaled.systems.End *= 3600
    scaled.events.Time *= 3600
    scaled.model["reference"] *= 3600
    c, e, _ = tables(scaled)
    np.testing.assert_allclose(c["Fitted failures"], counts["Fitted failures"])
    np.testing.assert_allclose(e["Rescaled gap"], events["Rescaled gap"])
    np.testing.assert_allclose(
        e["Conditional event position"].dropna().astype(float),
        events["Conditional event position"].dropna().astype(float),
    )
    c, e, _ = tables(r, "1")
    assert c.System.tolist() == ["1"] and e.Event.tolist() == ["Censored tail"]
    fig = chart(r, plot_view=VIEWS[2], diagnostic_system="1")
    assert len(fig.data) == 1 and "No failure" in fig.layout.annotations[0].text
    with pytest.raises(ValueError):
        tables(r, "missing")


def test_ties_failure_at_end_and_censored_endpoint_not_counted():
    r = analyze(history([[2, 2, 4, 4], [1, 10]]))
    c, e, n = tables(r)
    assert c["Observed failures"].tolist() == [3, 1] and c["Tied failure ages"].tolist() == [1, 0]
    assert e[e.System == "0"].Event.tolist() == ["Failure"] * 3
    assert e[e.System == "0"]["Rescaled gap"].iloc[1] == 0
    assert any("Tied" in message for message in n)
    fig = chart(r, plot_view=VIEWS[1])
    first = fig.data[0]
    at_end = np.asarray(first.y)[np.asarray(first.x) == 4]
    assert len(at_end) == 2 and at_end[-1] - at_end[0] == pytest.approx(1)
    assert first.x[-1] == 4 and first.y[-1] == pytest.approx(c.iloc[0]["Count residual"])


def test_conditional_pp_shape_is_separate_from_count_scale():
    r = fixture_result()
    c, e, _ = tables(r)
    r.model["log_mcf"] += np.log(3)
    c2, e2, _ = tables(r)
    np.testing.assert_allclose(
        e["Conditional event position"].dropna().astype(float),
        e2["Conditional event position"].dropna().astype(float),
    )
    np.testing.assert_allclose(c2["Fitted failures"], 3 * c["Fitted failures"])
    np.testing.assert_allclose(e2["Rescaled gap"], 3 * e["Rescaled gap"])


def test_saved_results_diagnostics_do_not_refit_and_legacy_is_explicit(monkeypatch):
    r = fixture_result()
    restored = unpack(json.loads(json.dumps(pack(r), allow_nan=False)))
    monkeypatch.setattr(
        "repairable.fit_growth", lambda *a: pytest.fail("Diagnostics must not refit")
    )
    c, _e, _ = tables(restored)
    pd.testing.assert_frame_equal(c, tables(r)[0], check_dtype=False)
    for view in VIEWS:
        fig = chart(restored, plot_view=view, forecast_multiple=100)
        assert len(fig.data) > 1
        for trace in fig.data:
            assert len(trace.x) == len(trace.y)
    restored.events = pd.DataFrame()
    assert "Run analysis once" in tables(restored)[2][0]
    assert chart(restored, plot_view=VIEWS[0]).layout.annotations
    r.model = None
    assert "Fit a growth model" in tables(r)[2][0]


def test_extreme_residual_curve_does_not_crash_on_underflow():
    r = fixture_result()
    r.model["beta"] = 1e5
    for view in VIEWS:
        assert chart(r, plot_view=view)
    np.testing.assert_allclose(cumulative(r.model, [0, 10]), [0, 4])
    r.model["log_mcf"] = 1000
    assert "outside" in chart(r, plot_view=VIEWS[0]).layout.annotations[0].text


def test_report_selected_diagnostic_scope_without_refitting(monkeypatch):
    r = fixture_result()
    run = {
        "id": "diag-test",
        "created_at": now(),
        "analysis_name": "Count diagnostics",
        "dataset_name": "Machine histories",
        "settings": SETTINGS,
        "view": {**VIEW, "plot_view": VIEWS[0], "diagnostic_system": "1"},
        "data": [],
        "data_hash": "test",
        "notes": "",
        "result": pack(r),
    }
    monkeypatch.setattr("repairable.fit_growth", lambda *a: pytest.fail("No report refit"))
    html, pdf = build_report("Diagnostics", [run])
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for value in ["Diagnostic scope", "Diagnostic system counts", "Pearson residual"]:
        assert value in text
    assert b"Descriptive diagnostics" in html


def test_ui_diagnostic_views_save_scope_survive_stale_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "repairable")
    by_label(app.checkbox, "Plan to an MTBF target").check().run()
    by_label(app.number_input, "Target MTBF").set_value(234.0).run()
    for view in VIEWS:
        by_label(app.selectbox, "Chart").set_value(view).run()
        assert not app.exception and not app.error
        assert by_label(app.selectbox, "Diagnostic system").value == "All systems"
    by_label(app.selectbox, "Diagnostic system").set_value("S2").run()
    by_label(app.selectbox, "Confidence level").set_value(99).run()
    by_label(app.button, "Run analysis →").click().run()
    assert by_label(app.selectbox, "Diagnostic system").value == "S2"
    store = ProjectStore(app.session_state.project_path)
    doc, *_ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert run["view"]["diagnostic_system"] == "S2" and run["view"]["target_mtbf"] == 234.0
    monkeypatch.setattr("repairable_ui.analyze", lambda *a: pytest.fail("No refit on reopening"))
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert by_label(reopened.selectbox, "Chart").value == VIEWS[-1]
    by_label(reopened.selectbox, "Chart").set_value("Cumulative failures").run()
    assert by_label(reopened.number_input, "Target MTBF").value == 234.0
