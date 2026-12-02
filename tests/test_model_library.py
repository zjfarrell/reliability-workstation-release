import json
from copy import deepcopy

import pytest
from test_app import analysis_app, by_label

from analysis import sample_data
from model_library import (
    catalog,
    create_maintenance,
    maintenance_source,
    newer_reference,
    overview_rows,
    reference,
    source_reference,
)
from projects import ProjectStore, fingerprint, import_project_archive, new_project, project_root


def saved(doc, identifier="run-1", date="2026-09-22T10:00:00+00:00", beta=2.0):
    a = doc["analyses"][0]
    d = doc["datasets"][0]
    return {
        "id": identifier,
        "created_at": date,
        "analysis_id": a["id"],
        "analysis_name": a["name"],
        "dataset_id": d["id"],
        "dataset_name": d["name"],
        "data_hash": "data-hash",
        "settings": deepcopy(a["settings"]),
        "view": deepcopy(a["view"]),
        "data": deepcopy(d["rows"]),
        "fingerprint": fingerprint(d["rows"], a["settings"]),
        "result": {
            "confidence": 0.95,
            "fits": {
                "Weibull": {
                    "method": "MLE",
                    "parameters": {
                        "alpha": 1200.0,
                        "beta": beta,
                        "alpha_SE": 100.0,
                        "beta_SE": 0.2,
                        "Cov_alpha_beta": 1.0,
                    },
                }
            },
        },
    }


def test_references_pin_identity_units_uncertainty_and_ignore_view_changes():
    doc = new_project("Bearings", sample_data())
    first = saved(doc)
    ref = reference(first, "Weibull", doc["id"])
    assert ref["analysis_id"] == doc["analyses"][0]["id"]
    assert ref["uncertainty"]["parameters"]["Cov_alpha_beta"] == 1.0
    same = saved(doc, "run-2", "2026-09-22T11:00:00+00:00")
    same["view"]["plot_view"] = "Density"
    assert newer_reference(ref, [same, first]) is None
    changed = saved(doc, "run-3", "2026-09-22T12:00:00+00:00", beta=3.0)
    assert newer_reference(ref, [first, changed, same])["run_id"] == "run-3"
    assert ref["parameters"]["beta"] == 2.0
    assert len(catalog([first, changed, same], doc["id"])) == 1
    json.dumps(ref, allow_nan=False)


def test_alt_reference_keeps_stress_conditions_and_covariance_order():
    doc = new_project("ALT", sample_data())
    run = saved(doc)
    run["result"].update(workspace="alt")
    run["result"]["fits"] = {
        "Weibull / Power": {
            "parameters": {"a": 2.0, "n": -2.0, "beta": 3.0},
            "parameter_order": ["a", "n", "beta"],
            "covariance": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        }
    }
    run["settings"].update(stress_unit="V", stress_type="Voltage")
    run["view"].update(use_stress=5.0)
    ref = reference(run, "Weibull / Power")
    assert ref["conditions"] == {"stress_type": "Voltage", "stress_unit": "V", "use_stress": 5.0}
    assert ref["uncertainty"]["parameter_order"] == ["a", "n", "beta"]
    with pytest.raises(ValueError, match="Life Data"):
        maintenance_source(ref)


def test_handoff_is_additive_and_legacy_source_remains_readable():
    doc = new_project("Bearings", sample_data())
    original = deepcopy(doc)
    run = saved(doc)
    ref = reference(run, "Weibull", doc["id"])
    new = create_maintenance(doc, ref)
    plan = new["analyses"][-1]
    assert doc == original and new["datasets"][0] == doc["datasets"][0]
    assert len(new["analyses"]) == 2 and plan["workspace"] == "maintenance"
    assert plan["settings"]["maintenance_source"]["reference"] == ref
    assert plan["settings"]["current_interval"] == 1200.0
    legacy = maintenance_source(ref)
    legacy.pop("reference")
    assert source_reference(legacy, [run], doc["id"]) == ref
    assert "reference" not in legacy
    from maintenance import SETTINGS, calculate

    assert calculate({**SETTINGS, "maintenance_source": legacy}).beta == 2.0
    bad = deepcopy(ref)
    bad["project_id"] = "another-project"
    with pytest.raises(ValueError, match="this project"):
        create_maintenance(doc, bad)


def test_overview_all_types_drafts_changed_inputs_and_newer_sources():
    doc = new_project("Bearings", sample_data())
    first = saved(doc)
    a = doc["analyses"][0]
    a["last_run_id"] = first["id"]
    doc = create_maintenance(doc, reference(first, "Weibull", doc["id"]))
    rows = overview_rows(doc, [first])
    assert [r["Result"] for r in rows] == ["Saved result", "Draft"]
    changed = saved(doc, "new-fit", "2026-09-22T12:00:00+00:00", 3.0)
    doc["analyses"][0]["last_run_id"] = changed["id"]
    assert overview_rows(doc, [changed, first])[1]["Source status"] == "Newer fit available"
    doc["datasets"][0]["rows"][0]["Time"] += 1
    rows = overview_rows(doc, [changed, first])
    assert rows[0]["Result"] == "Inputs changed"
    assert "source inputs changed" in rows[1]["Source status"]


def test_ui_direct_handoff_overview_navigation_update_and_reopen(monkeypatch):
    app = analysis_app(timeout=90)
    original = deepcopy(app.session_state.project_doc["datasets"][0])
    origin_id = app.session_state.project_doc["active_analysis"]
    by_label(app.button, "Create maintenance plan").click().run()
    assert not app.exception and not app.error
    plan_id = app.session_state.project_doc["active_analysis"]
    pinned = deepcopy(app.session_state.p_maintenance_source)
    assert pinned["reference"]["analysis_id"] == origin_id
    assert app.session_state.project_doc["datasets"][0] == original
    by_label(app.number_input, "Preventive replacement cost").set_value(150.0).run()
    by_label(app.button, "Open source analysis").click().run()
    assert not app.exception and app.session_state.project_doc["active_analysis"] == origin_id
    # A genuine new fit, with new fixed shape, must not change the existing plan.
    by_label(app.number_input, "Fixed Weibull shape β").set_value(3.0).run()
    by_label(app.button, "Run analysis →").click().run()
    assert not app.exception and not app.error
    by_label(app.button, "Project overview").click().run()
    assert not app.exception
    assert "Newer fit available" in app.dataframe[0].value["Source status"].tolist()
    by_label(app.selectbox, "Filter by type").set_value("Maintenance").run()
    assert app.dataframe[0].value["Type"].tolist() == ["Maintenance"]
    from test_app import open_project_analysis

    open_project_analysis(app, plan_id)
    assert not app.exception and app.session_state.p_maintenance_source == pinned
    assert by_label(app.number_input, "Preventive replacement cost").value == 150.0
    by_label(app.button, "Update to newer fit").click().run()
    assert not app.exception and not app.error
    assert app.session_state.p_maintenance_source["beta"] == 3.0
    assert app.session_state.p_maintenance_source["run_id"] != pinned["run_id"]
    assert by_label(app.number_input, "Preventive replacement cost").value == 150.0
    store = ProjectStore(app.session_state.project_path)
    imported = ProjectStore(import_project_archive(store.export()))
    imported_doc, *_ = imported.load()
    plan = next(a for a in imported_doc["analyses"] if a["id"] == plan_id)
    assert plan["settings"]["maintenance_source"] == app.session_state.p_maintenance_source
    monkeypatch.setattr(
        "maintenance.calculate", lambda *a: pytest.fail("Reopen must use saved results")
    )
    reopened = analysis_app(timeout=90)
    assert not reopened.exception and not reopened.error
    assert reopened.session_state.result.source["beta"] == 3.0


def test_ui_overview_model_handoff_and_project_switch():
    app = analysis_app(timeout=90)
    by_label(app.button, "Project overview").click().run()
    assert not app.exception and not app.tabs
    assert "Project work" in {s.value for s in app.subheader}
    assert "Belongs to" in app.dataframe[0].value
    from test_app import open_project_analysis

    open_project_analysis(app, app.session_state.project_doc["active_analysis"])
    by_label(app.selectbox, "Model to explore").set_value("Weibull").run()
    by_label(app.button, "Create maintenance plan").click().run()
    assert not app.exception and app.session_state.result.source["reference"]["model"] == "Weibull"
    by_label(app.button, "Project overview").click().run()
    second = new_project("Second project", sample_data())
    second_path = project_root() / second["id"]
    ProjectStore(second_path).save(second, 0)
    app.run()
    by_label(app.selectbox, "Project").set_value(str(second_path)).run()
    assert not app.exception and app.session_state.project_doc["id"] == second["id"]
    assert app.dataframe[0].value["Result"].tolist() == ["Draft"]
    by_label(app.button, "Return to analysis").click().run()
    assert not app.exception and not app.error


def test_model_disappearing_from_latest_run_does_not_offer_stale_update():
    doc = new_project("Bearings", sample_data())
    first = saved(doc)
    ref = reference(first, "Weibull")
    second = saved(doc, "new", "2026-09-22T12:00:00+00:00", 3.0)
    removed = saved(doc, "removed", "2026-09-22T13:00:00+00:00")
    removed["result"]["fits"] = {}
    assert newer_reference(ref, [removed, second, first]) is None
