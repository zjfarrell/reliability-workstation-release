"""A small, fully owned demonstration. All observations are synthetic."""

import hashlib
from copy import deepcopy
from pathlib import Path

import pandas as pd

from analysis import fit_models
from mission_workspace import calculate as mission_calculate
from mission_workspace import source_from_run
from organization import create_owned_analysis, create_system, empty_project, owner_snapshot
from parts import create_part, pin_model
from projects import ProjectStore, encode, fingerprint, frame_rows, identifier, now
from snapshots import pack
from system_reliability import calculate as system_calculate
from system_reliability import part_node


def snapshot(doc, analysis, result):
    from result_records import evidence

    data = next(d for d in doc["datasets"] if d["id"] == analysis["dataset_id"])
    return {
        "id": identifier(),
        "created_at": now(),
        "analysis_id": analysis["id"],
        "workspace": analysis["workspace"],
        "analysis_name": analysis["name"],
        "dataset_id": data["id"],
        "dataset_name": data["name"],
        "engineering_evidence": evidence(data),
        "data": deepcopy(data["rows"]),
        "data_hash": hashlib.sha256(encode(data["rows"]).encode()).hexdigest(),
        "settings": deepcopy(analysis["settings"]),
        "view": deepcopy(analysis["view"]),
        "notes": analysis["notes"],
        "owner": owner_snapshot(doc, analysis),
        "fingerprint": fingerprint(data["rows"], analysis["settings"]),
        "result": pack(result),
    }


def build_example(root):
    doc = empty_project("Example · Cooling unit")
    doc["example_note"] = (
        "Synthetic example: controller + power supply + two parallel cooling fans. All observations are demonstration data."
    )
    path = Path(root) / doc["id"]
    store = ProjectStore(path)
    version, _ = store.save(doc, 0)

    def save_result(a, result):
        nonlocal version
        run = snapshot(doc, a, result)
        a["last_run_id"] = run["id"]
        version, _ = store.save(doc, version, run=run)
        return run

    parts = []
    for name, number, model, failed, censored in [
        (
            "Controller",
            "CTRL-01",
            "Exponential",
            [2100, 4900, 8300, 11700, 15100, 18200],
            [20000, 22000, 24000, 25000],
        ),
        (
            "Power supply",
            "PWR-01",
            "Weibull",
            [1700, 2800, 3800, 5100, 6400, 7900, 8800, 10200],
            [11000, 12000, 13000],
        ),
        (
            "Cooling fan",
            "FAN-01",
            "Weibull",
            [900, 1600, 2100, 2700, 3400, 4100, 4900, 5800, 6800],
            [7000, 7500, 8000],
        ),
    ]:
        part = create_part(doc, name, number, "A")
        parts.append(part)
        a = create_owned_analysis(doc, "part:" + part["id"], name + " · life data", "life")
        a["settings"]["models"] = [model]
        a["view"].update(selected=model, mission=1000.0)
        a["notes"] = "Synthetic demonstration observations, not qualification evidence."
        data = pd.DataFrame(
            {
                "Time": failed + censored,
                "Status": ["Failed"] * len(failed) + ["Censored"] * len(censored),
                "Count": 1,
            }
        )
        d = next(d for d in doc["datasets"] if d["id"] == a["dataset_id"])
        d.update(name=name + " · example observations", rows=frame_rows(data))
        d["engineering_evidence"] = {
            "origin": "Synthetic",
            "reference": "Built-in Cooling unit example",
            "conditions": "Demonstration observations; not qualification evidence.",
        }
        result = fit_models(data, [model])
        run = save_result(a, result)
        pin_model(part, source_from_run(run, model))
    system = create_system(doc, "Cooling unit", "SYS-01", "A")
    key = "system:" + system["id"]
    a = next(a for a in doc["analyses"] if a["id"] == system["analysis_id"])
    fan1 = part_node(parts[2])
    fan1["name"] = "Fan 1"
    fan2 = part_node(parts[2])
    fan2["name"] = "Fan 2"
    a["settings"]["tree"]["children"] = [
        part_node(parts[0]),
        part_node(parts[1]),
        {
            "id": identifier(),
            "name": "Cooling · either fan",
            "kind": "parallel",
            "children": [fan1, fan2],
        },
    ]
    a["view"].update(mission=1000.0, horizon=15000.0)
    save_result(a, system_calculate(a["settings"], a["view"]))
    profile_analysis = create_owned_analysis(doc, key, "Daily operation", "mission")
    profile = next(
        p for p in doc["profiles"] if p["id"] == profile_analysis["settings"]["profile"]["id"]
    )
    profile["rows"] = [
        {"Block": "Running", "Duration": 8.0, "Duty": 1.0},
        {"Block": "Idle", "Duration": 16.0, "Duty": 0.0},
    ]
    profile_analysis["settings"]["profile"] = deepcopy(profile)
    profile_analysis["notes"] = (
        "Operating profile for the cooling unit. Individual Part analyses can reference this profile."
    )
    # The fan references the System-owned profile; it does not take ownership.
    fan_analysis = create_owned_analysis(
        doc, "part:" + parts[2]["id"], "Fan · daily operation", "mission"
    )
    unused = fan_analysis["settings"]["profile"]["id"]
    doc["profiles"] = [p for p in doc["profiles"] if p["id"] != unused]
    fan_analysis["settings"].update(
        profile=deepcopy(profile), mission_source=deepcopy(parts[2]["model"]), repetitions=30.0
    )
    save_result(fan_analysis, mission_calculate(fan_analysis["settings"]))
    plan = create_owned_analysis(doc, key, "Cooling unit · demonstration test", "planning")
    plan["settings"].update(
        mission=1000.0,
        reliability=95.0,
        confidence=90.0,
        conditions="Normal operating conditions",
        criterion="System performs its function for 1,000 operating hours.",
    )
    from planning import calculate_plan

    save_result(plan, calculate_plan(plan["settings"]))
    doc["active_analysis"] = system["analysis_id"]
    version, _ = store.save(doc, version)
    return path
