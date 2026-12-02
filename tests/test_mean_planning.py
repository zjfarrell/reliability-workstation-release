import io
import json
import math

import pytest
from pypdf import PdfReader
from reliability.Reliability_testing import reliability_test_planner
from scipy.stats import chi2, poisson
from test_app import analysis_app, by_label, navigate

from mean_planning import ENDINGS, INTERVALS, bound, calculate_mean, maximum_failures, mean_chart
from planning import PLAN_SETTINGS
from projects import ProjectStore, fingerprint, import_project_archive
from reports import build_report
from snapshots import pack, unpack


def settings(**changes):
    return {**PLAN_SETTINGS, "mode": "MTBF / MTTF", **changes}


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("solve", ["Total exposure", "Mean-life lower bound", "Confidence"])
def test_all_continuous_solvers_match_library(ending, interval, solve):
    setup = settings(
        mean_ending=ending,
        mean_interval=interval,
        mean_solve=solve,
        mean_failures=7,
        mean_exposure=19520.0,
        mean_confidence=80.0,
        mean_target=1800.0,
    )
    result = calculate_mean(setup)
    kwargs = dict(
        MTBF=1800.0,
        number_of_failures=7,
        CI=0.8,
        test_duration=19520.0,
        one_sided=interval == INTERVALS[0],
        time_terminated=ending == ENDINGS[0],
        print_results=False,
    )
    missing = {
        "Total exposure": "test_duration",
        "Mean-life lower bound": "MTBF",
        "Confidence": "CI",
    }[solve]
    kwargs[missing] = None
    expected = reliability_test_planner(**kwargs)
    actual = {"test_duration": result.exposure, "MTBF": result.lower, "CI": result.confidence}[
        missing
    ]
    assert actual == pytest.approx(getattr(expected, missing), rel=1e-12)


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("interval", INTERVALS)
def test_failure_solver_is_maximal_and_terminates(ending, interval):
    result = calculate_mean(
        settings(mean_solve="Failures", mean_ending=ending, mean_interval=interval)
    )
    assert result.lower >= result.target
    assert (
        bound(result.exposure, result.failures + 1, result.confidence, ending, interval)
        < result.target
    )
    if ending == "Fixed exposure":
        expected = reliability_test_planner(
            MTBF=1000.0,
            test_duration=10000.0,
            CI=0.9,
            one_sided=interval == INTERVALS[0],
            print_results=False,
        )
        assert result.failures == expected.number_of_failures
    # Fixed-failure search intentionally starts at 1; upstream starts with df=0.


def test_zero_failure_result_and_independent_poisson_acceptance():
    result = calculate_mean(settings())
    assert result.exposure == pytest.approx(-1000 * math.log(0.1))
    assert math.exp(-result.exposure / 1000) == pytest.approx(0.1)
    for failures in [0, 1, 5, 50]:
        result = calculate_mean(settings(mean_failures=failures))
        assert poisson.cdf(failures, result.exposure / 1000) == pytest.approx(0.1)
    assert maximum_failures(-1000 * math.log(0.1), 1000, 0.9, "Fixed exposure", INTERVALS[0]) == 0


def test_mean_labels_and_bounds_are_distinct_from_point_estimate():
    a = calculate_mean(
        settings(mean_solve="Mean-life lower bound", mean_failures=4, mean_interval=INTERVALS[1])
    )
    b = calculate_mean(
        settings(
            mean_measure="MTBF",
            mean_solve="Mean-life lower bound",
            mean_failures=4,
            mean_interval=INTERVALS[1],
        )
    )
    assert a.lower == b.lower and a.measure != b.measure
    assert a.point_estimate == 2500.0
    assert a.lower < a.point_estimate < a.upper
    zero = calculate_mean(settings(mean_solve="Mean-life lower bound", mean_interval=INTERVALS[1]))
    assert zero.point_estimate is None and zero.upper is None
    assert zero.lower == pytest.approx(20000 / chi2.isf(0.05, 2))
    restored = unpack(json.loads(json.dumps(pack(zero), allow_nan=False)))
    assert restored.lower == zero.lower
    assert mean_chart(restored).data[0].y[-1] == pytest.approx(2 * zero.lower)


@pytest.mark.parametrize(
    "changes",
    [
        {"mean_ending": "Fixed failure count"},
        {"mean_exposure": None, "mean_solve": "Mean-life lower bound"},
        {"mean_target": 0},
        {"mean_target": float("nan")},
        {"mean_confidence": 100},
        {"mean_confidence": None},
        {"mean_failures": -1},
        {"mean_failures": 1.2},
        {"mean_failures": True},
        {"mean_solve": "Failures", "mean_exposure": 1.0},
        {"mean_solve": "Failures", "mean_exposure": 1e12, "mean_target": 1.0},
        {"mean_solve": "Confidence", "mean_exposure": 1.0, "mean_interval": INTERVALS[1]},
    ],
)
def test_invalid_or_impossible_inputs(changes):
    with pytest.raises(ValueError):
        calculate_mean(settings(**changes))


def test_low_confidence_and_old_fingerprints():
    result = calculate_mean(settings(mean_solve="Confidence", mean_exposure=100.0))
    assert 0 < result.confidence < 0.5 and result.notices
    assert result.lower == pytest.approx(1000.0)
    for mode in ["Plan a test", "Plan test duration"]:
        old = {k: v for k, v in PLAN_SETTINGS.items() if not k.startswith("mean_")}
        assert fingerprint([], {**old, "mode": mode}) == fingerprint(
            [], {**PLAN_SETTINGS, "mode": mode}
        )


def test_ui_modes_autosave_reopen_export_report_and_invalid_draft(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "planning")
    by_label(app.selectbox, "Task").set_value("MTBF / MTTF").run()
    assert not app.exception and not app.error
    assert app.session_state.result.exposure == pytest.approx(2302.58509299)
    by_label(app.radio, "Measure").set_value("MTBF").run()
    by_label(app.selectbox, "Solve for").set_value("Mean-life lower bound").run()
    by_label(app.number_input, "Failures").set_value(5).run()
    by_label(app.selectbox, "Confidence interval").set_value(INTERVALS[1]).run()
    by_label(app.selectbox, "Test ends at").set_value("Fixed failure count").run()
    by_label(app.selectbox, "Exposure unit").set_value("cycles").run()
    assert not app.exception and not app.error
    expected = app.session_state.result.lower
    for choice in ["Failures", "Confidence", "Total exposure", "Mean-life lower bound"]:
        by_label(app.selectbox, "Solve for").set_value(choice).run()
        assert not app.exception and not app.error
    assert by_label(app.number_input, "Failures").value == 5
    assert app.session_state.result.lower == expected
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert run["result"]["measure"] == "MTBF" and run["result"]["unit"] == "cycles"
    html, pdf = build_report(doc["name"], [store.get_run(doc["analyses"][0]["last_run_id"]), run])
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "MTBF lower bound" in text and "Fixed failure count" in text and "cycles" in text
    assert b"Constant-rate MTBF/MTTF" in html
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run["id"]) == run
    by_label(app.number_input, "Failures").set_value(0).run()
    assert app.error and not app.exception and not app.metric
    doc, _, _ = store.load()
    assert doc["analyses"][-1]["settings"]["mean_failures"] == 0
    assert store.get_run(doc["analyses"][-1]["last_run_id"])["result"]["failures"] == 5
    by_label(app.number_input, "Failures").set_value(5).run()
    by_label(app.selectbox, "Task").set_value("Plan a test").run()
    assert not app.exception and not app.error
    by_label(app.selectbox, "Task").set_value("MTBF / MTTF").run()
    assert app.session_state.result.lower == expected
    monkeypatch.setattr(
        "mean_ui.calculate_mean",
        lambda *a, **k: pytest.fail(
            "Saved mean-life calculations must reopen without recalculation"
        ),
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert reopened.session_state.result.lower == expected
