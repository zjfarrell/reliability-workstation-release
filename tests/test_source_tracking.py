from copy import deepcopy

import pytest
from test_app import analysis_app, by_label, navigate
from test_model_library import saved

from analysis import sample_data
from model_library import catalog
from projects import ProjectStore, new_project
from source_tracking import adapt, source_status, updated_settings


def test_status_distinguishes_draft_changes_new_fit_and_removed_model():
    doc = new_project("Test", sample_data())
    run = saved(doc)
    doc["analyses"][0]["last_run_id"] = run["id"]
    from data_assets import analysis_fingerprint

    run["fingerprint"] = analysis_fingerprint(doc["datasets"][0], doc["analyses"][0]["settings"])
    source = adapt(run, {"model": "Weibull"}, "mission")
    assert source_status(source, [run], doc, "mission")["message"] == "Pinned saved fit"
    doc["datasets"][0]["rows"][0]["Time"] += 5
    assert source_status(source, [run], doc, "mission")["dirty"]
    view = deepcopy(run)
    view.update(id="view", created_at="2026-09-23")
    view["view"]["plot_view"] = "Density"
    assert source_status(source, [view, run], doc, "mission")["candidate"] is None
    newer = saved(doc, "new", "2026-09-24", beta=3.0)
    assert source_status(source, [newer, view, run], doc, "mission")["candidate"]["run_id"] == "new"
    removed = deepcopy(newer)
    removed.update(id="removed", created_at="2026-09-25")
    removed["result"]["fits"] = {}
    status = source_status(source, [removed, newer, run], doc, "mission")
    assert status["candidate"] is None and "incompatible" in status["message"]
    assert not catalog([removed, newer, run])
    assert "unavailable" in source_status(source, [], doc, "mission")["message"]


def test_copy_update_preserves_other_values_and_rejects_unit_reinterpretation():
    from stress_strength import SETTINGS

    settings = deepcopy(SETTINGS)
    before = deepcopy(settings)
    candidate = {
        "unit": "MPa",
        "model": "Normal",
        "parameters": {"mu": 33.0, "sigma": 2.0},
        "run_id": "new",
    }
    updated, notes = updated_settings(settings, candidate, "stress_strength", "s")
    assert settings == before and updated["t_parameters"] == settings["t_parameters"]
    assert updated["s_parameters"]["Normal"] == candidate["parameters"] and notes
    with pytest.raises(ValueError, match="shared units"):
        updated_settings(settings, {**candidate, "unit": "hours"}, "stress_strength", "s")


def test_explorer_scenario_identity_survives_renaming_and_family_changes():
    from stress_strength import saved_sources

    doc = new_project("Test", sample_data())
    run = saved(doc)
    run["result"] = {
        "workspace": "explorer",
        "scenarios": [
            {"label": "Scenario A", "model": "Normal", "parameters": {"mu": 10.0, "sigma": 2.0}}
        ],
    }
    run["settings"]["unit"] = "MPa"
    source = next(iter(saved_sources([run]).values()))
    changed = deepcopy(run)
    changed.update(id="new", created_at="2026-09-24", analysis_name="Renamed")
    changed["result"]["scenarios"][0].update(
        model="Weibull", parameters={"alpha": 20.0, "beta": 3.0}
    )
    for pinned in [
        source,
        {k: v for k, v in source.items() if k not in {"scenario", "analysis_id"}},
    ]:
        result = source_status(pinned, [changed, run], doc, "stress_strength")
        assert result["candidate"]["model"] == "Weibull"
    changed["result"]["scenarios"] = []
    assert source_status(source, [changed, run], doc, "stress_strength")["candidate"] is None


def test_mission_update_preserves_profile_and_checks_channel_compatibility():
    from mission_workspace import SETTINGS, new_profile

    doc = new_project("Test", sample_data())
    run = saved(doc)
    source = adapt(run, {"model": "Weibull"}, "mission")
    settings = {
        **deepcopy(SETTINGS),
        "profile": new_profile(source),
        "mission_source": source,
        "repetitions": 2.5,
    }
    newer = deepcopy(source)
    newer["run_id"] = "new"
    updated, _ = updated_settings(settings, newer, "mission")
    assert updated["profile"] == settings["profile"] and updated["repetitions"] == 2.5
    newer["unit"] = "cycles"
    with pytest.raises(ValueError, match="Cannot convert"):
        updated_settings(settings, newer, "mission")


@pytest.mark.parametrize("destination", ["mission", "explorer", "stress_strength"])
def test_ui_roundtrip_and_explicit_update_preserve_destination(destination):
    app = analysis_app(timeout=90)
    by_label(app.selectbox, "Model to explore").set_value("Weibull").run()
    if destination == "mission":
        by_label(app.button, "Apply a mission profile").click().run()
        by_label(app.number_input, "Profile repetitions").set_value(2.5).run()
        field = "mission_source"
    else:
        navigate(app, destination)
        selector = by_label(app.selectbox, "Model source")
        run = next(
            r
            for r in ProjectStore(app.session_state.project_path).runs()
            if r["result"].get("fits")
        )
        selector.set_value(run["id"] + " / Weibull").run()
        if destination == "stress_strength":
            by_label(app.text_input, "Shared unit").set_value("hours").run()
        by_label(app.button, "Use saved parameters").click().run()
        field = "e_source" if destination == "explorer" else "s_source"
        if destination == "explorer":
            by_label(app.number_input, "Target value").set_value(321.0).run()
        else:
            by_label(app.number_input, "Strength A · Location μ").set_value(150.0).run()
    assert not app.exception and not app.error
    doc = deepcopy(app.session_state.project_doc)
    target = next(a for a in doc["analyses"] if a["id"] == doc["active_analysis"])
    pinned = deepcopy(app.session_state["p_" + field])
    by_label(app.button, "Open source analysis").click().run()
    by_label(app.number_input, "Fixed Weibull shape β").set_value(3.0).run()
    by_label(app.button, "Return to " + target["name"]).click().run()
    assert app.session_state["p_" + field] == pinned
    assert any("source inputs changed" in c.value for c in app.caption)
    by_label(app.button, "Open source analysis").click().run()
    by_label(app.button, "Run analysis →").click().run()
    by_label(app.button, "Return to " + target["name"]).click().run()
    assert app.session_state["p_" + field] == pinned
    assert any("Newer fit available" in c.value for c in app.caption)
    by_label(app.button, "Update to newer fit").click().run()
    assert not app.exception and not app.error
    assert app.session_state["p_" + field]["run_id"] != pinned["run_id"]
    if destination == "mission":
        assert app.session_state.p_profile == target["settings"]["profile"]
        assert app.session_state.p_repetitions == 2.5
        assert (
            app.session_state.p_mission_source["payload"]["fits"]["Weibull"]["parameters"]["beta"]
            == 3.0
        )
    elif destination == "explorer":
        assert (
            app.session_state.p_target == 321.0
            and app.session_state.p_e_parameters["Weibull"]["beta"] == 3.0
        )
    else:
        assert app.session_state.p_t_parameters["Normal"]["mu"] == 150.0
        assert app.session_state.p_s_parameters["Weibull"]["beta"] == 3.0


def test_ui_same_analysis_mode_source_return_and_update():
    from minimal_repair import POLICY

    app = analysis_app(timeout=90)
    navigate(app, "repairable")
    source_id = app.session_state.project_doc["active_analysis"]
    run_id = app.session_state.project_doc["analyses"][-1]["last_run_id"]
    by_label(app.selectbox, "Analysis type").set_value("maintenance").run()
    by_label(app.selectbox, "Maintenance policy").set_value(POLICY).run()
    by_label(app.selectbox, "Model source").set_value(run_id).run()
    by_label(app.number_input, "Minimal repair cost per failure").set_value(123.0).run()
    target = app.session_state.p_analysis_name
    by_label(app.button, "Open source analysis").click().run()
    assert by_label(app.selectbox, "Analysis type").value == "repairable"
    assert app.session_state.project_doc["active_analysis"] == source_id
    # Choose a different supported fitting method and save a new growth fit.
    selector = by_label(app.selectbox, "Growth model")
    selector.set_value("Duane regression").run()
    by_label(app.button, "Run analysis →").click().run()
    by_label(app.button, "Return to " + target).click().run()
    assert by_label(app.selectbox, "Analysis type").value == "maintenance"
    assert app.session_state.p_minimal_repair_cost == 123.0
    assert app.session_state.p_minimal_source["run_id"] == run_id
    by_label(app.button, "Update to newer fit").click().run()
    assert not app.exception and not app.error
    assert app.session_state.p_minimal_repair_cost == 123.0
    assert app.session_state.p_minimal_source["run_id"] != run_id


@pytest.mark.parametrize("destination", ["mission", "minimal"])
def test_repairable_updates_ignore_other_saved_analysis_modes(destination):
    doc = new_project("Test", sample_data())
    run = saved(doc)
    run["workspace"] = "repairable"
    run["result"] = {
        "workspace": "repairable",
        "method": "Crow–AMSAA MLE",
        "model": {"beta": 2.0, "reference": 100.0, "log_mcf": 1.0},
    }
    source = adapt(run, {"model": None}, destination)
    newer = deepcopy(run)
    newer.update(id="new", created_at="2026-09-24")
    newer["result"]["model"]["beta"] = 3.0
    other = deepcopy(newer)
    other.update(id="maintenance", created_at="2026-09-25", workspace="maintenance")
    other["result"] = {"workspace": "maintenance"}
    assert (
        source_status(source, [other, newer, run], doc, destination)["candidate"]["run_id"] == "new"
    )


def test_physics_mission_tracks_selected_design_only():
    doc = new_project("Test", sample_data())
    run = saved(doc)
    run["workspace"] = "physics_mechanism"
    run["result"] = {
        "workspace": "physics_mechanism",
        "designs": [
            {"label": "Design A", "projected": 100.0},
            {"label": "Design B", "projected": 200.0},
        ],
    }
    source = adapt(run, {"model": "Design A"}, "mission")
    newer = deepcopy(run)
    newer.update(id="new", created_at="2026-09-24")
    newer["result"]["designs"][1]["projected"] = 300.0
    assert source_status(source, [newer, run], doc, "mission")["candidate"] is None
    newer["result"]["designs"][0]["projected"] = 150.0
    assert source_status(source, [newer, run], doc, "mission")["candidate"]["run_id"] == "new"


def test_ui_nested_source_navigation_preserves_test_plan_and_profile():
    app = analysis_app(timeout=90)
    by_label(app.button, "Apply a mission profile").click().run()
    by_label(app.number_input, "Profile repetitions").set_value(1.5).run()
    mission_name = app.session_state.p_analysis_name
    by_label(app.button, "Create test plan for this mission").click().run()
    plan_name = app.session_state.p_analysis_name
    before = deepcopy(app.session_state.project_doc["analyses"][-1]["settings"])
    by_label(app.button, "Open mission analysis").click().run()
    by_label(app.button, "Open source analysis").click().run()
    by_label(app.button, "Return to " + mission_name).click().run()
    assert app.session_state.p_repetitions == 1.5
    by_label(app.button, "Return to " + plan_name).click().run()
    assert app.session_state.project_doc["analyses"][-1]["settings"] == before
    assert not app.exception and not app.error


def test_thermal_mission_update_keeps_hour_profile_with_cycle_model():
    from test_mission_workspace import run_for
    from test_thermal_fitting import settings

    from mechanism_models import calculate
    from mission_workspace import SETTINGS, new_profile
    from source_tracking import parameter_rows

    config = settings()
    run = run_for(calculate(config), config)
    source = adapt(run, {"model": "Design A"}, "mission")
    profile = new_profile(source)
    assert profile["unit"] == "hours"
    source["unit"] = "cycles"
    result, _ = updated_settings({**deepcopy(SETTINGS), "profile": profile}, source, "mission")
    assert result["profile"] == profile
    assert "Weibull shape beta" in parameter_rows(source)
