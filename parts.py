"""Project part records and explicit, immutable model selection."""

from copy import deepcopy

from mission_workspace import source_from_run
from projects import identifier
from source_tracking import latest_runs


def create_part(doc, name, number="", revision=""):
    name = name.strip()
    if not name:
        raise ValueError("Enter a part name.")
    part = {
        "id": identifier(),
        "name": name,
        "number": number.strip(),
        "revision": revision.strip(),
        "description": "",
        "model": None,
    }
    doc.setdefault("parts", []).append(part)
    return part


def models_for(doc, part, runs):
    ids = {a["id"] for a in doc["analyses"] if a.get("part_id") == part["id"]}
    result = {}
    for run in latest_runs(runs):
        if run["analysis_id"] not in ids or run["result"].get("workspace", "life") not in {
            "life",
            "alt",
        }:
            continue
        for model in run["result"].get("fits", {}):
            try:
                source = source_from_run(run, model)
            except ValueError:
                continue
            result[run["id"] + " / " + model] = source
    return result


def assign_analyses(doc, part, selected):
    for a in doc["analyses"]:
        if a["id"] in selected:
            if a.get("system_id") or a.get("part_id") not in {None, part["id"]}:
                raise ValueError("This analysis already belongs to another part.")
            if a.get("workspace") == "system":
                raise ValueError("System analyses cannot belong to a part.")
    for a in doc["analyses"]:
        if a["id"] in selected:
            a["part_id"] = part["id"]
        elif a.get("part_id") == part["id"]:
            a.pop("part_id")


def pin_model(part, source):
    part["model"] = deepcopy(source)
