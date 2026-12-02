import io
import json
import math

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import analysis_app, by_label, navigate

from planning import PLAN_SETTINGS
from projects import ProjectStore, fingerprint, import_project_archive
from reports import build_report
from sequential_planning import calculate_sequential, parse_outcomes, sequential_chart
from snapshots import pack, unpack


def settings(**changes):
    return {**PLAN_SETTINGS, "mode": "Sequential testing", **changes}


@pytest.mark.parametrize(
    "good,bad,alpha,beta", [(99, 90, 5, 10), (95, 80, 10, 5), (99.9, 99, 1, 2)]
)
def test_boundaries_match_upstream_for_every_displayed_row(good, bad, alpha, beta):
    result = calculate_sequential(
        settings(seq_good=good, seq_bad=bad, seq_alpha=alpha, seq_beta=beta, seq_horizon=500)
    )
    # Upstream 0.9.0 replaces impossible integers with strings in an int column;
    # pandas 3 rejects that legacy operation. Test its equations directly when
    # the installed pandas cannot construct the upstream table.
    p1, p2 = 1 - good / 100, 1 - bad / 100
    d = math.log(p2 / p1) + math.log((1 - p1) / (1 - p2))
    h1 = math.log((alpha / 100) / (1 - beta / 100)) / d
    h2 = math.log((beta / 100) / (1 - alpha / 100)) / d
    s = math.log((1 - p1) / (1 - p2)) / d
    n = np.arange(501)
    a = np.floor(s * n + h2)
    r = np.ceil(s * n - h1)
    a[a < 0] = np.nan
    r[r > n] = np.nan
    np.testing.assert_allclose(result.boundaries.iloc[:, 1], a, equal_nan=True)
    np.testing.assert_allclose(result.boundaries.iloc[:, 2], r, equal_nan=True)


def test_nist_example_accept_continue_and_first_rejection():
    assert calculate_sequential(settings()).decision == "Ready"
    assert calculate_sequential(settings(seq_outcomes=", ".join(["P"] * 23))).decision == "Continue"
    accepted = calculate_sequential(settings(seq_outcomes=", ".join(["P"] * 24)))
    assert accepted.decision == "Accept" and accepted.stop_at == 24
    example = [0] * 13 + [1] + [0] * 17 + [1] + [0] * 5 + [1]
    result = calculate_sequential(settings(seq_outcomes=",".join(map(str, example))))
    assert result.decision == "Reject" and result.stop_at == 38 and result.failures == 3
    for n, f in [(1, 0), (2, 2), (24, 0), (24, 3)]:
        llr = f * math.log(0.1 / 0.01) + (n - f) * math.log(0.9 / 0.99)
        status = (
            "Accept"
            if llr <= math.log(0.1 / 0.95)
            else "Reject"
            if llr >= math.log(0.9 / 0.05)
            else "Continue"
        )
        row = result.boundaries.iloc[n]
        assert (status == "Accept") == (f <= row.iloc[1])
        assert (status == "Reject") == (f >= row.iloc[2])


@pytest.mark.parametrize("outcome,expected", [("P", "Accept"), ("F", "Reject")])
def test_exact_boundary_equality(outcome, expected):
    result = calculate_sequential(
        settings(seq_good=80.0, seq_bad=20.0, seq_alpha=20.0, seq_beta=20.0, seq_outcomes=outcome)
    )
    assert result.decision == expected and result.stop_at == 1


def test_first_crossing_is_not_reversed_by_later_entries_and_roundtrips():
    result = calculate_sequential(settings(seq_outcomes=", ".join(["P"] * 24 + ["F"] * 20)))
    assert (
        result.decision == "Accept"
        and result.entered == 44
        and result.tested == 24
        and result.failures == 0
    )
    assert (result.history.Decision.iloc[24:] == "After stop (excluded)").all()
    assert result.notices
    chart = sequential_chart(result)
    assert max(chart.data[2].x) == 24
    restored = unpack(json.loads(json.dumps(pack(result), allow_nan=False)))
    assert restored.decision == result.decision and restored.outcomes == result.outcomes
    pd.testing.assert_frame_equal(restored.comparison, result.comparison)
    rejected = calculate_sequential(settings(seq_outcomes=", ".join(["F"] * 2 + ["P"] * 100)))
    assert rejected.decision == "Reject" and rejected.stop_at == 2


def test_input_order_matters_and_display_range_does_not_end_test():
    first = calculate_sequential(settings(seq_outcomes=", ".join(["F"] * 2 + ["P"] * 24)))
    second = calculate_sequential(settings(seq_outcomes=", ".join(["P"] * 24 + ["F"] * 2)))
    assert first.decision == "Reject" and second.decision == "Accept"
    limited = calculate_sequential(settings(seq_horizon=1, seq_outcomes="P P P"))
    assert limited.decision == "Continue" and limited.horizon == 3
    assert parse_outcomes("pass, F; 0\n1 p FAIL") == [0, 1, 0, 1, 0, 1]


@pytest.mark.parametrize(
    "changes",
    [
        {"seq_good": 90.0, "seq_bad": 90.0},
        {"seq_good": 80.0},
        {"seq_good": 100.0},
        {"seq_bad": 0.0},
        {"seq_alpha": 0.0},
        {"seq_beta": 50.0},
        {"seq_good": None},
        {"seq_beta": float("nan")},
        {"seq_outcomes": "P, pending, F"},
        {"seq_outcomes": "0101"},
        {"seq_outcomes": "P " * 10001},
        {"seq_horizon": 0},
        {"seq_horizon": 1.5},
        {"seq_mission": None},
        {"seq_criterion": ""},
    ],
)
def test_invalid_plan_or_incomplete_outcome_is_rejected(changes):
    with pytest.raises(ValueError):
        calculate_sequential(settings(**changes))


def test_new_defaults_do_not_invalidate_previous_workspaces():
    old = {k: v for k, v in PLAN_SETTINGS.items() if not k.startswith("seq_")}
    for mode in ["Plan a test", "Plan test duration", "MTBF / MTTF"]:
        assert fingerprint([], {**old, "mode": mode}) == fingerprint(
            [], {**PLAN_SETTINGS, "mode": mode}
        )


def test_ui_recording_lock_autosave_reports_export_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "planning")
    by_label(app.selectbox, "Task").set_value("Sequential testing").run()
    assert not app.exception and not app.error and app.metric[0].value == "Ready"
    by_label(app.button, "Record pass").click().run()
    assert (
        app.metric[0].value == "Continue"
        and by_label(app.number_input, "Good reliability (%)").disabled
    )
    by_label(app.text_area, "Outcomes in test order").set_value("P " * 24).run()
    assert app.metric[0].value == "Accept" and by_label(app.button, "Record failure").disabled
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert run["result"]["stop_at"] == 24
    html, pdf = build_report(doc["name"], [run])
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Accept" in text and "Wald" in text and "False acceptance target" in text
    assert b"first boundary crossing" in html
    restored = ProjectStore(import_project_archive(store.export()))
    assert restored.get_run(run["id"]) == run
    by_label(app.text_area, "Outcomes in test order").set_value("P, pending").run()
    assert not app.exception and app.error and not app.metric
    doc, _, _ = store.load()
    assert doc["analyses"][-1]["settings"]["seq_outcomes"] == "P, pending"
    assert doc["analyses"][-1]["last_run_id"] == run["id"]
    by_label(app.text_area, "Outcomes in test order").set_value("P " * 24).run()
    by_label(app.selectbox, "Task").set_value("MTBF / MTTF").run()
    by_label(app.selectbox, "Task").set_value("Sequential testing").run()
    assert not app.exception and not app.error and app.metric[0].value == "Accept"
    monkeypatch.setattr(
        "sequential_ui.calculate_sequential",
        lambda *a, **k: pytest.fail("Saved decisions must reopen without recalculating"),
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error and reopened.metric[0].value == "Accept"
