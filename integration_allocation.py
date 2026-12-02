"""Attach only authoritative saved allocation requirements to evidence results."""

import hashlib
import json
from copy import deepcopy

from allocation_workflow import assessment, assessment_rows, requirement, requirement_rows
from snapshots import table


def attach(run, request):
    dataset = request.get("dataset")
    if dataset:
        current = run.get("tool_inputs", {}).get("rows", run.get("data", []))
        source_rows = dataset.get("rows", [])
        digest = hashlib.sha256(json.dumps(source_rows, sort_keys=True).encode()).hexdigest()
        run["dataset_id"] = dataset["id"]
        run["dataset_name"] = dataset["name"]
        run["dataset_reference"] = {
            "id": dataset["id"],
            "revision": dataset["revision"],
            "name": dataset["name"],
            "source_hash": digest,
            "modified": current != source_rows
            or any(run["settings"].get(k) != v for k, v in dataset.get("metadata", {}).items()),
        }
    ref = request.get("dependencies", {}).get("allocation")
    if not ref:
        return run
    if not isinstance(ref, dict) or set(ref) != {"run_id", "group_id"}:
        raise ValueError("Choose a saved allocation requirement.")
    source = next((r for r in request.get("sources", []) if r["id"] == ref["run_id"]), None)
    if source is None:
        raise ValueError("The allocation result is unavailable.")
    req = requirement(source, ref["group_id"])
    if req.get("kind", "part") == "subsystem":
        if (
            run["workspace"] not in {"system", "system_allocation"}
            or req["system_id"] != run["owner"]["id"]
        ):
            raise ValueError("Choose an allocation requirement belonging to this System.")
        if req["revision"] != request["owner"].get("revision", ""):
            raise ValueError(
                "System revision changed. Review the allocation before linking new work."
            )
    else:
        if run["workspace"] not in {"life", "planning"} or req["part_id"] != run["owner"]["id"]:
            raise ValueError("Choose an allocation requirement belonging to this Part.")
        if req["revision"] != request["owner"].get("revision", ""):
            raise ValueError(
                "Part revision changed. Review the allocation before linking new work."
            )
    run["allocation_requirement"] = deepcopy(req)
    run["dependencies"] = deepcopy(request.get("dependencies", {}))
    run["allocation_assessment"] = assessment(run)
    import pandas as pd

    run["result"]["allocated_requirement"] = table(
        pd.DataFrame(requirement_rows(req), columns=["Requirement", "Value"])
    )
    run["result"]["allocation_assessment"] = table(
        pd.DataFrame(assessment_rows(run["allocation_assessment"]), columns=["Assessment", "Value"])
    )
    return run
