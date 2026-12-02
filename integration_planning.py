"""Complete Test Planning settings and engine dispatch for the web interface."""

import json
from copy import deepcopy
from math import isfinite
from typing import Any

import duration_planning
import mean_planning
import planning
import sequential_planning
from snapshots import pack, unpack

MODES = [
    "Plan a test",
    "Plan test duration",
    "MTBF / MTTF",
    "Sequential testing",
    "Evaluate a test",
]
UNITS = ["hours", "cycles", "days", "months", "years", "missions", "minutes", "seconds"]


def configuration():
    return {
        "values": {
            k: deepcopy(v)
            for k, v in planning.PLAN_SETTINGS.items()
            if k not in {"duration_source", "mission_profile_source", "mission_ref"}
        },
        "modes": MODES,
        "units": UNITS,
        "solves": mean_planning.SOLVES,
        "endings": mean_planning.ENDINGS,
        "intervals": mean_planning.INTERVALS,
    }


def settings_from_request(request) -> dict[str, Any]:
    supplied = request.get("settings", {})
    allowed = configuration()["values"]
    if not isinstance(supplied, dict) or set(supplied) - set(allowed):
        raise ValueError("Unsupported Test Planning settings.")
    settings: dict[str, Any] = deepcopy(planning.PLAN_SETTINGS)
    settings.update(deepcopy(supplied))
    mode = settings["mode"]
    for key, default in allowed.items():
        value = settings[key]
        if isinstance(default, (int, float)):
            # Preserve incomplete drafts in inactive tasks. A source-unit change
            # intentionally clears durations; solving duration does not use its
            # previous value as an input.
            inactive = (
                (key.startswith("duration_") and mode != "Plan test duration")
                or (key.startswith("mean_") and mode != "MTBF / MTTF")
                or (key.startswith("seq_") and mode != "Sequential testing")
                or (key == "duration_time" and settings["duration_solve"] == "Test duration")
                or (key == "duration_units" and settings["duration_solve"] == "Sample size")
            )
            if inactive and value == "":
                continue
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not isfinite(value)
            ):
                raise ValueError(f"{key}: enter a finite number.")
        elif not isinstance(value, str) or len(value) > (100000 if key == "seq_outcomes" else 2000):
            raise ValueError(f"{key}: enter supported text.")
    if settings["mode"] not in MODES:
        raise ValueError("Choose a supported planning task.")
    for key in ["unit", "mean_unit", "seq_unit"]:
        if settings[key] not in UNITS:
            raise ValueError("Choose a supported exposure unit.")
    dependencies = request.get("dependencies", {})
    if not isinstance(dependencies, dict) or set(dependencies) - {"source", "protocol", "mission"}:
        raise ValueError("Unsupported planning dependencies.")
    if "mission" in dependencies and "protocol" in dependencies:
        raise ValueError("Cite a mission or a saved mission profile, not both.")
    sources = {r["id"]: r for r in request.get("sources", [])}
    for key, ref in dependencies.items():
        if key == "mission":
            settings.update(cited_mission(ref, request.get("missions", []), settings["unit"]))
            continue
        if not isinstance(ref, dict):
            raise ValueError("Choose a saved source reference.")
        run = sources.get(ref.get("run_id"))
        if not run or run["owner"]["id"] != request["owner"]["id"]:
            raise ValueError("The source must belong to this Part.")
        if key == "source":
            source = duration_planning.source_from_run(run, ref.get("model"))
            settings["duration_source"] = source
            settings["duration_source_mode"] = "Saved analysis"
        else:
            if run.get("workspace") != "mission":
                raise ValueError("Choose a saved mission profile.")
            mission = unpack(run["result"])
            if mission.metric != "Reliability":
                raise ValueError("Pass/fail planning requires a lifetime mission model.")
            settings.update(
                mission=float(mission.timeline.Elapsed.iloc[-1]),
                unit=mission.unit,
                mission_profile_source={
                    "run_id": run["id"],
                    "analysis_id": run["analysis_id"],
                    "analysis_name": run["analysis_name"],
                    "profile": deepcopy(mission.profile),
                    "repetitions": mission.repetitions,
                    "model": deepcopy(mission.source),
                },
            )
    return settings


def cited_mission(ref, missions, unit):
    """A project mission as a test plan's operating life: its total length in the plan's unit."""
    from mission_workspace import time_factor

    if not isinstance(ref, dict) or not isinstance(ref.get("id"), str):
        raise ValueError("Choose a mission in this project.")
    mission = next((m for m in missions if isinstance(m, dict) and m.get("id") == ref["id"]), None)
    if not mission or mission.get("archived"):
        raise ValueError("Choose an active mission in this project.")
    if ref.get("version") != mission.get("version"):
        raise ValueError(mission["name"] + " has changed. Update the plan to its latest version.")
    phases = mission.get("phases") or []
    if not phases:
        raise ValueError(mission["name"] + " has no phases.")
    if unit == "missions":
        length = 1.0
    else:
        try:
            length = sum(float(p["duration"]) * time_factor(p["unit"], unit) for p in phases)
        except ValueError:
            raise ValueError(
                "Choose a time unit, or missions, for a mission's operating life."
            ) from None
    return {
        "mission": length,
        "mission_ref": {
            "id": mission["id"],
            "version": mission["version"],
            "name": mission["name"],
            "length": length,
            "phases": [
                {"name": p["name"], "duration": p["duration"], "unit": p["unit"]} for p in phases
            ],
        },
    }


def evaluate(request):
    settings = settings_from_request(request)
    mode = settings["mode"]
    if mode == "Plan test duration":
        result = duration_planning.calculate_duration(settings)
        figure = duration_planning.duration_chart(result)
        notes = duration_planning.DURATION_ASSUMPTIONS
    elif mode == "MTBF / MTTF":
        result = mean_planning.calculate_mean(settings)
        figure = mean_planning.mean_chart(result)
        notes = mean_planning.ASSUMPTIONS
    elif mode == "Sequential testing":
        result = sequential_planning.calculate_sequential(settings)
        figure = sequential_planning.sequential_chart(result)
        notes = sequential_planning.ASSUMPTIONS
    else:
        result = planning.calculate_plan(settings)
        figure = planning.plan_chart(result)
        notes = planning.ASSUMPTIONS
    packed = pack(result)
    packed.setdefault("fits", {})
    packed.setdefault("notices", [])
    return settings, packed, notes, json.loads(figure.to_json())
