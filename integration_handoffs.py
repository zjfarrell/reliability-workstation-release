"""Create linked work using the same ownership and requirements as Streamlit."""

from copy import deepcopy
from typing import Any

from data_assets import KINDS, metadata
from integration_projects import dependencies


def create(request: dict[str, Any]) -> dict[str, Any]:
    run, project = request["run"], request["project"]
    source = {
        "id": run["analysis_id"],
        "dataset_id": run.get("dataset_id", ""),
        "name": run["analysis_name"],
        "workspace": run["workspace"],
        "settings": deepcopy(run["settings"]),
        "view": deepcopy(run["view"]),
        run["owner"]["kind"] + "_id": run["owner"]["id"],
    }
    doc: dict[str, Any] = {
        "parts": project["parts"],
        "systems": project["systems"],
        "analyses": [source],
        "datasets": [],
        "organization_version": 1,
        "active_analysis": source["id"],
    }
    action = request["operation"]
    if action == "allocation":
        from allocation_workflow import create_work

        doc = create_work(doc, run, request["group_ids"], request["kind"])
    elif action == "mission_plan":
        from mission_workspace import create_test_plan

        doc = create_test_plan(doc, run)
    elif action == "mechanism_alt":
        from mechanism_models import prepare_alt

        prepare_alt(doc, source)
    elif action in {"model_duration", "model_maintenance"}:
        from model_library import create_duration, create_maintenance, reference

        doc = (create_duration if action == "model_duration" else create_maintenance)(
            doc, reference(run, request["model"])
        )
    else:
        raise ValueError("Choose a supported linked analysis.")
    assets = []
    for analysis in doc["analyses"][1:]:
        dataset = next(d for d in doc["datasets"] if d["id"] == analysis["dataset_id"])
        owner_id = analysis.get("part_id") or analysis.get("system_id")
        analysis.update(owner_id=owner_id, revision=0, dependencies=dependencies(analysis))
        if dataset["workspace"] in KINDS:
            dataset.update(metadata=metadata(doc, dataset)[0], revision=0, owner_id=owner_id)
            assets.append({"collection": "datasets", "asset": dataset})
            analysis["dataset_reference"] = {"id": dataset["id"], "revision": 1}
        assets.append({"collection": "analyses", "asset": analysis})
    return {"assets": assets, "analysis_id": doc["active_analysis"]}


def model_catalog(runs):
    from integration_mission import model_options
    from model_library import duration_source, maintenance_source, reference

    options = model_options(runs)["sources"]
    indexed = {(s["run_id"], s["model"]): s for s in options}
    for run in runs:
        if run["result"].get("workspace", "life") not in {"life", "alt"}:
            continue
        for model in run["result"]["fits"]:
            ref = reference(run, model)
            key = (run["id"], model)
            source = indexed.get(key) or {
                "run_id": run["id"],
                "model": model,
                "kind": ref["workspace"],
                "owner_id": run["owner"]["id"],
                "owner_name": run["owner"].get("name", ""),
                "name": run["analysis_name"],
                "created_at": run["created_at"],
                "unit": ref["unit"],
            }
            source["can_pin"] = key in indexed
            for name, validator in [
                ("can_duration", duration_source),
                ("can_maintenance", maintenance_source),
            ]:
                try:
                    validator(ref)
                    source[name] = True
                except (ValueError, KeyError):
                    source[name] = False
            if key not in indexed:
                options.append(source)
    return {"sources": options}
