import io
import json
import math
from copy import deepcopy

import numpy as np
import pytest
from pypdf import PdfReader
from reliability.Reliability_testing import sample_size_no_failures
from test_app import (
    analysis_app,
    by_label,
    navigate,
    new_analysis_page,
)

from duration_planning import (
    calculate_duration,
    duration_chart,
    saved_sources,
    source_from_run,
    source_key,
)
from planning import PLAN_SETTINGS
from projects import ProjectStore, fingerprint, import_project_archive
from reports import build_report
from snapshots import pack, unpack


def settings(**changes):
    return {
        **PLAN_SETTINGS,
        "mode": "Plan test duration",
        "duration_source_mode": "Assumed shape",
        **changes,
    }


def source_run(model="Weibull", parameters=None, dual=False, unit="hours"):
    alt = " / " in model
    setup = {"unit": unit, "stress_unit": "°C", "stress_name": "Temperature"}
    if dual:
        setup.update(stress_unit2="%RH", stress_name2="Humidity")
    data = [
        {"Stress": s, **({"Stress2": h} if dual else {})}
        for s, h in [(60, 40), (60, 80), (100, 40), (100, 80)]
    ]
    return {
        "id": "source-run",
        "analysis_id": "source-analysis",
        "analysis_name": "Source fit",
        "created_at": "2026-09-19T12:00:00Z",
        "settings": setup,
        "view": {"use_stress": 25.0, "use_stress2": 50.0},
        "data": data,
        "data_hash": "original-data",
        "result": {
            "workspace": "alt" if alt else "life",
            "fits": {model: {"parameters": parameters or {"alpha": 1000.0, "beta": 2.0}}},
        },
    }


@pytest.mark.parametrize("shape", [0.5, 1.0, 2.0, 5.0])
@pytest.mark.parametrize("lifetimes", [0.5, 1.0, 2.0])
def test_sample_size_matches_upstream_weibull_exposure(shape, lifetimes):
    result = calculate_duration(
        settings(duration_solve="Sample size", duration_time=lifetimes * 1000, duration_beta=shape)
    )
    assert result.units == sample_size_no_failures(
        0.95, CI=0.9, lifetimes=lifetimes, weibull_shape=shape, print_results=False
    )
    assert result.lower_bound >= 0.95
    assert (result.units - 1) * lifetimes**shape < math.log(0.1) / math.log(0.95)


@pytest.mark.parametrize("shape", [0.5, 1.0, 2.0, 5.0])
def test_duration_formula_and_inverse(shape):
    result = calculate_duration(settings(duration_beta=shape, duration_units=10))
    expected = 1000 * (math.log(0.1) / math.log(0.95) / 10) ** (1 / shape)
    assert result.duration == pytest.approx(expected)
    assert result.lower_bound == pytest.approx(0.95)
    inverse = calculate_duration(
        settings(
            duration_beta=shape,
            duration_solve="Sample size",
            duration_time=result.duration * (1 + 1e-12),
        )
    )
    assert inverse.units == 10
    restored = unpack(json.loads(json.dumps(pack(result), allow_nan=False)))
    assert restored.duration == result.duration
    chart = duration_chart(restored)
    assert np.all(np.diff(chart.data[0].y) < 0)


@pytest.mark.parametrize(
    "model,params,dual,expected",
    [
        (
            "Weibull / Exponential",
            {"a": 2500.0, "b": 1.0, "beta": 2.0},
            False,
            math.exp(2500 * (1 / 298.15 - 1 / 363.15)),
        ),
        ("Weibull / Power", {"a": 10000.0, "n": -2.0, "beta": 1.5}, False, (298.15 / 363.15) ** -2),
        (
            "Weibull / Eyring",
            {"a": 2500.0, "c": 1.0, "beta": 2.0},
            False,
            math.exp(2500 * (1 / 298.15 - 1 / 363.15)) * 363.15 / 298.15,
        ),
        (
            "Weibull / Dual Exponential",
            {"a": 2500.0, "b": 100.0, "c": 1.0, "beta": 2.0},
            True,
            math.exp(2500 * (1 / 298.15 - 1 / 363.15) + 100 * (1 / 50 - 1 / 85)),
        ),
        (
            "Weibull / Power Exponential",
            {"a": 2500.0, "n": -2.0, "c": 1.0, "beta": 2.0},
            True,
            math.exp(2500 * (1 / 298.15 - 1 / 363.15)) * (50 / 85) ** -2,
        ),
        (
            "Weibull / Dual Power",
            {"m": -2.0, "n": -1.5, "c": 10000.0, "beta": 2.0},
            True,
            (298.15 / 363.15) ** -2 * (50 / 85) ** -1.5,
        ),
    ],
)
def test_saved_alt_all_relationships_have_correct_acceleration(model, params, dual, expected):
    source = source_from_run(source_run(model, params, dual), model)
    result = calculate_duration(settings(duration_source=source))
    assert result.acceleration == pytest.approx(expected)
    baseline = calculate_duration(settings(duration_beta=params["beta"]))
    assert result.duration == pytest.approx(baseline.duration / expected)
    assert result.notices


@pytest.mark.parametrize(
    "change",
    [
        {"mission": None},
        {"duration_beta": 0},
        {"duration_beta": float("nan")},
        {"duration_units": 0},
        {"duration_units": 1.5},
        {"duration_units": True},
        {"duration_solve": "Sample size", "duration_time": None},
        {"duration_solve": "Sample size", "duration_time": 1e-10},
        {"duration_source_mode": "Saved analysis"},
        {"reliability": 100},
    ],
)
def test_invalid_durations_do_not_produce_results(change):
    with pytest.raises(ValueError):
        calculate_duration(settings(**change))


def test_sources_are_pinned_and_ineligible_models_excluded():
    old = source_run()
    old["result"]["fits"]["Weibull 3P"] = {
        "parameters": {"alpha": 1000.0, "beta": 2.0, "gamma": 10.0}
    }
    source = source_from_run(old, "Weibull")
    new = deepcopy(old)
    new["id"] = "newer-run"
    new["result"]["fits"]["Weibull"]["parameters"]["beta"] = 4.0
    found = saved_sources([new, old])
    assert len(found) == 1 and source_key(source) not in found
    result = calculate_duration(settings(duration_source=source))
    assert result.shape == 2.0
    old["result"]["fits"]["Weibull"]["parameters"]["beta"] = 9.0
    assert source["parameters"]["beta"] == 2.0
    with pytest.raises(ValueError, match="time unit"):
        calculate_duration(settings(duration_source=source, unit="days"))
    with pytest.raises(ValueError):
        source_from_run(old, "Weibull 3P")


def test_existing_binomial_fingerprint_is_preserved():
    legacy = {key: value for key, value in PLAN_SETTINGS.items() if not key.startswith("duration_")}
    assert fingerprint([], legacy) == fingerprint([], PLAN_SETTINGS)


def test_duration_ui_saved_source_switch_restore_export_and_report(monkeypatch):
    app = analysis_app(timeout=90)
    navigate(app, "planning")
    by_label(app.selectbox, "Task").set_value("Plan test duration").run()
    assert not app.exception and not app.error and len(app.metric) == 0
    store = ProjectStore(app.session_state.project_path)
    sources = saved_sources(store.runs())
    key = next(iter(sources))
    by_label(app.selectbox, "Model source").set_value(key).run()
    assert not app.exception and not app.error and len(app.metric) == 3
    by_label(app.number_input, "Test units").set_value(20).run()
    expected = app.session_state.result.duration
    doc, _, _ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    assert (
        run["result"]["kind"] == "duration"
        and run["settings"]["duration_source"]["run_id"] == sources[key]["run_id"]
    )
    assert run["result"]["units"] == 20
    by_label(app.selectbox, "Task").set_value("Plan a test").run()
    assert not app.exception and not app.error
    by_label(app.selectbox, "Task").set_value("Plan test duration").run()
    assert app.session_state.result.duration == expected
    by_label(app.selectbox, "Solve for").set_value("Sample size").run()
    assert not app.exception and not app.error
    by_label(app.number_input, "Test duration per unit (hours)").set_value(expected * 1.001).run()
    assert app.metric[0].value == "20"
    doc, _, _ = store.load()
    run = store.get_run(doc["analyses"][-1]["last_run_id"])
    html, pdf = build_report(doc["name"], [store.get_run(doc["analyses"][0]["last_run_id"]), run])
    report_text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    assert "Confidence is conditional" in report_text and "Source run" in report_text
    assert b"Units versus duration" in html
    imported = ProjectStore(import_project_archive(store.export()))
    assert imported.get_run(run["id"]) == run
    monkeypatch.setattr(
        "duration_ui.calculate_duration",
        lambda *a, **k: pytest.fail("Saved duration plans must reopen without recalculating"),
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert reopened.session_state.result.units == 20


def test_duration_ui_alt_source_units_and_invalid_draft():
    app = analysis_app(timeout=90)
    navigate(app, "planning")
    by_label(app.selectbox, "Task").set_value("Plan test duration").run()
    source = source_from_run(
        source_run(
            "Weibull / Power Exponential",
            {"a": 2500.0, "n": -2.0, "c": 1.0, "beta": 2.0},
            True,
            unit="days",
        ),
        "Weibull / Power Exponential",
    )
    # Embedded source can be reopened even if its original analysis is absent.
    store = ProjectStore(app.session_state.project_path)
    doc, version, _ = store.load()
    doc["analyses"][-1]["settings"].update(
        duration_source=source, duration_source_mode="Saved analysis", unit="days"
    )
    store.save(doc, version)
    app = analysis_app(timeout=90)
    assert not app.exception and not app.error

    assert (
        len(
            [
                x
                for x in app.number_input
                if x.label.startswith(
                    ("Use Temperature", "Test Temperature", "Use Humidity", "Test Humidity")
                )
            ]
        )
        == 4
    )
    by_label(app.number_input, "Test Humidity (%RH)").set_value(101.0).run()
    assert app.error and not app.metric
    store = ProjectStore(app.session_state.project_path)
    doc, _, _ = store.load()
    assert doc["analyses"][-1]["settings"]["duration_test_stress2"] == 101.0
    assert (
        store.get_run(doc["analyses"][-1]["last_run_id"])["settings"]["duration_test_stress2"]
        != 101.0
    )
    # Changing to an hours-based source requires new time inputs, not relabeling days.
    life = next(source_key(s) for s in saved_sources(store.runs()).values() if s["kind"] == "life")
    by_label(app.selectbox, "Model source").set_value(life).run()
    assert not app.exception and not app.error and not app.metric
    assert any("Enter the required operating life" in message.value for message in app.info)
    assert app.session_state.p_mission is None and app.session_state.p_duration_time is None
    by_label(app.selectbox, "Task").set_value("Plan a test").run()
    assert not app.exception and app.error and not app.metric
    by_label(app.selectbox, "Task").set_value("Plan test duration").run()
    by_label(app.number_input, "Operating life").set_value(1000.0).run()
    assert not app.exception and not app.error


def test_new_duration_analysis_stays_selected_and_keeps_other_plan():
    app = analysis_app(timeout=90)
    navigate(app, "planning")
    original = app.session_state.project_doc["active_analysis"]
    by_label(app.selectbox, "Task").set_value("Evaluate a test").run()
    new_analysis_page(app)
    by_label(app.text_input, "New analysis name").set_value("Duration plan")
    by_label(app.button, "Create analysis").click().run()
    created = app.session_state.project_doc["active_analysis"]
    assert created != original and by_label(app.selectbox, "Analysis").value == created
    by_label(app.selectbox, "Task").set_value("Plan test duration").run()
    by_label(app.selectbox, "Model source").set_value("Assumed shape").run()
    assert not app.exception and not app.error
    assert app.session_state.project_doc["active_analysis"] == created
    by_label(app.selectbox, "Analysis").set_value(original).run()
    assert by_label(app.selectbox, "Task").value == "Evaluate a test"
    by_label(app.selectbox, "Analysis").set_value(created).run()
    assert by_label(app.selectbox, "Task").value == "Plan test duration"
    assert not app.exception and not app.error
