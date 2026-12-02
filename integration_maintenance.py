"""Both original maintenance policies with server-resolved immutable model sources."""

import json
from copy import deepcopy
from math import isfinite
from typing import Any

import maintenance
import minimal_repair
from snapshots import pack


def configuration():
    return {
        "values": {
            k: deepcopy(v) for k, v in maintenance.SETTINGS.items() if not k.endswith("_source")
        },
        "policies": ["Age replacement", minimal_repair.POLICY],
        "units": ["hours", "cycles", "days", "months", "years", "missions", "minutes", "seconds"],
    }


def evaluate(request):
    config = configuration()
    supplied = request.get("settings", {})
    if not isinstance(supplied, dict) or set(supplied) - set(config["values"]):
        raise ValueError("Unsupported maintenance settings.")
    settings: dict[str, Any] = {**deepcopy(maintenance.SETTINGS), **deepcopy(supplied)}
    for key, default in config["values"].items():
        value = settings[key]
        if isinstance(default, (int, float)):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not isfinite(value)
            ):
                raise ValueError(f"{key}: enter a finite number.")
        elif not isinstance(value, str) or not value.strip() or len(value) > 100:
            raise ValueError(f"{key}: enter supported text.")
    dependencies = request.get("dependencies", {})
    if not isinstance(dependencies, dict) or set(dependencies) - {"source", "minimal_source"}:
        raise ValueError("Unsupported maintenance references.")
    sources = {r["id"]: r for r in request.get("sources", [])}
    for key, ref in dependencies.items():
        if not isinstance(ref, dict) or ref.get("run_id") not in sources:
            raise ValueError("Choose a saved model.")
        run = deepcopy(sources[ref["run_id"]])
        run.setdefault("data_hash", "Unrecorded (legacy web result)")
        if key == "source":
            if run["owner"]["id"] != request["owner"]["id"]:
                raise ValueError("The lifetime model must belong to this Part.")
            settings["maintenance_source"] = maintenance.source_from_run(run)
            settings["unit"] = run["settings"]["unit"]
        else:
            settings["minimal_source"] = minimal_repair.source_from_run(run)
            settings["minimal_unit"] = run["settings"]["unit"]
    result = maintenance.calculate(settings)
    packed = pack(result)
    packed.setdefault("fits", {})
    return (
        settings,
        packed,
        maintenance.notes(result),
        json.loads(maintenance.chart(result).to_json()),
    )
