from copy import deepcopy

import pytest
from test_app import (
    analysis_app,
    by_label,
    navigate,
    open_project_analysis,
    project_page,
)
from test_duration_planning import source_run

from analysis import sample_data
from model_library import (
    create_duration,
    duration_source,
    duration_source_changes,
    newer_reference,
    reference,
)
from planning import PLAN_SETTINGS
from projects import ProjectStore, import_project_archive, new_project


@pytest.mark.parametrize("dual", [False, True])
def test_alt_reference_and_handoff_are_complete_pinned_copies(dual):
    model = "Weibull / Power Exponential" if dual else "Weibull / Exponential"
    params = (
        {"a": 2500.0, "c": 1.0, "n": -2.0, "beta": 2.0}
        if dual
        else {"a": 2500.0, "b": 1.0, "beta": 2.0}
    )
    run = source_run(model, params, dual)
    doc = new_project("ALT project", sample_data())
    ref = reference(run, model, doc["id"])
    original = deepcopy(doc)
    out = create_duration(doc, ref)
    settings = out["analyses"][-1]["settings"]
    assert doc == original and len(out["analyses"]) == 2
    assert settings["mode"] == "Plan test duration" and settings["mission"] is None
    assert settings["duration_use_stress"] == 25 and settings["duration_test_stress"] == 60
    if dual:
        assert settings["duration_use_stress2"] == 50 and settings["duration_test_stress2"] == 40
    assert settings["duration_source"]["stresses"] == ref["tested_stresses"]
    run["result"]["fits"][model]["parameters"]["beta"] = 9
    assert settings["duration_source"]["parameters"]["beta"] == 2
    assert settings["duration_source"]["reference"]["parameters"]["beta"] == 2


def test_update_keeps_custom_plan_and_resets_only_incompatible_units():
    model = "Weibull / Power Exponential"
    run = source_run(model, {"a": 2500.0, "c": 1.0, "n": -2.0, "beta": 2.0}, True)
    source = duration_source(reference(run, model))
    settings = {
        **PLAN_SETTINGS,
        "mode": "Plan test duration",
        "duration_source": source,
        "mission": 3500.0,
        "duration_time": 200.0,
        "duration_units": 31,
        "reliability": 99.0,
        "confidence": 95.0,
        "duration_use_stress": 35.0,
        "duration_test_stress": 85.0,
        "duration_use_stress2": 55.0,
        "duration_test_stress2": 75.0,
    }
    changed = deepcopy(run)
    changed["id"] = "new"
    changed["created_at"] = "2026-09-24T12:00:00Z"
    # Newer files explicitly store types; old files infer the identical types from units.
    changed["settings"].update(stress_type="Temperature", stress_type2="Humidity")
    changed["result"]["fits"][model]["parameters"]["beta"] = 3.0
    newer = newer_reference(source["reference"], [changed, run])
    updated, notes = duration_source_changes(settings, duration_source(newer))
    for k in (
        "mission",
        "duration_time",
        "duration_units",
        "reliability",
        "confidence",
        "duration_use_stress",
        "duration_test_stress",
        "duration_use_stress2",
        "duration_test_stress2",
    ):
        assert updated[k] == settings[k]
    assert updated["duration_source"]["parameters"]["beta"] == 3
    assert settings["duration_source"]["parameters"]["beta"] == 2
    changed["settings"].update(unit="days", stress_unit2="RH fraction")
    changed["view"]["use_stress2"] = 0.5
    for row in changed["data"]:
        row["Stress2"] /= 100
    updated, notes = duration_source_changes(settings, duration_source(reference(changed, model)))
    assert updated["mission"] is None and updated["duration_time"] is None
    assert updated["duration_use_stress2"] == 0.5 and updated["duration_test_stress2"] == 0.4
    assert updated["reliability"] == 99 and updated["duration_units"] == 31
    assert len(notes) == 2


def test_life_duration_handoff_update_export_reopen_and_legacy(monkeypatch):
    app = analysis_app(timeout=90)
    origin = app.session_state.project_doc["active_analysis"]
    by_label(app.button, "Create duration plan").click().run()
    assert not app.exception and not app.error and not app.metric
    plan = app.session_state.project_doc["active_analysis"]
    pinned = deepcopy(app.session_state.p_duration_source)
    assert pinned["reference"]["analysis_id"] == origin
    by_label(app.number_input, "Operating life").set_value(2400.0).run()
    by_label(app.number_input, "Test units").set_value(23).run()
    assert not app.exception and not app.error and app.session_state.result.units == 23
    by_label(app.button, "Open source analysis").click().run()
    by_label(app.number_input, "Fixed Weibull shape β").set_value(3.0).run()
    by_label(app.button, "Run analysis →").click().run()
    open_project_analysis(app, plan)
    assert app.session_state.p_duration_source == pinned
    by_label(app.button, "Update to newer fit").click().run()
    assert not app.exception and not app.error
    assert app.session_state.result.shape == 3 and app.session_state.result.units == 23
    assert app.session_state.result.mission == 2400
    project_page(app, "Reports")
    by_label(app.button, "Generate report").click().run()
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception and not app.error
    store = ProjectStore(app.session_state.project_path)
    archive = ProjectStore(import_project_archive(store.export()))
    doc, version, _ = archive.load()
    saved_plan = next(a for a in doc["analyses"] if a["id"] == plan)
    assert saved_plan["settings"]["duration_source"]["parameters"]["beta"] == 3
    # A legacy pinned source without a shared reference still opens its saved result.
    from projects import fingerprint, identifier

    run = archive.get_run(saved_plan["last_run_id"])
    run["settings"]["duration_source"].pop("reference")
    run["result"]["source"].pop("reference")
    saved_plan["settings"] = deepcopy(run["settings"])
    run["id"] = identifier()
    run["fingerprint"] = fingerprint([], run["settings"])
    saved_plan["last_run_id"] = run["id"]
    archive.save(doc, version, run=run)
    monkeypatch.setattr(
        "duration_ui.calculate_duration",
        lambda *a: pytest.fail("Reopening must use the saved result"),
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert reopened.session_state.result.units == 23


@pytest.mark.parametrize("dual", [False, True])
def test_alt_direct_duration_handoff(dual):
    app = analysis_app(timeout=90)
    navigate(app, "alt")
    model = "Weibull / Exponential"
    if dual:
        by_label(app.selectbox, "Number of stresses").set_value(2).run()
        by_label(app.button, "Load dual-stress example").click().run()
        model = "Weibull / Power Exponential"
        by_label(app.multiselect, "ALT models").set_value([model]).run()
        by_label(app.button, "Run ALT analysis →").click().run()
    by_label(app.selectbox, "Model to explore").set_value(model).run()
    by_label(app.button, "Create duration plan").click().run()
    assert not app.exception and not app.error
    assert app.session_state.p_duration_source["kind"] == "alt"
    assert (
        app.session_state.p_duration_source["reference"]["conditions"]["use_stress"]
        == app.session_state.p_duration_use_stress
    )
    if dual:
        assert app.session_state.p_duration_source["settings"]["stress_unit2"] == "%RH"
        assert (
            len(
                [
                    x
                    for x in app.number_input
                    if x.label.startswith(("Use ", "Test ")) and "%RH" in x.label
                ]
            )
            == 2
        )
    by_label(app.number_input, "Operating life").set_value(1000.0).run()
    assert not app.exception and not app.error and app.session_state.result.acceleration > 0
