"""Mission profiles, physical channels and predictions from pinned saved models."""

import json
from copy import deepcopy
from typing import Any

import mission_workspace as mission
from profile_columns import COLUMN_TYPES, add_column, remove_column
from snapshots import pack, table
from stress_units import OFFSETS, SCALES, convert_stress


def configuration() -> dict[str, Any]:
    profile = mission.new_profile()
    profile["id"] = "mission-draft"
    profile["draft"] = True
    return {
        "values": {
            "unit": "hours",
            "confidence": 95,
            "repetitions": 1,
            "profile": profile,
            "show_ci": True,
            "plot_view": "Prediction",
        },
        "column_types": COLUMN_TYPES,
        "hours": mission.HOURS,
        "scales": SCALES,
        "offsets": OFFSETS,
    }


def model_options(runs) -> dict[str, Any]:
    options = []
    for run in reversed(runs):
        kind = run["result"].get("workspace", "life")
        names = (
            list(run["result"].get("fits", {}))
            if kind in {"life", "alt"}
            else [d["label"] for d in run["result"].get("designs", [])]
            if kind == "physics_mechanism"
            else [None]
            if kind == "repairable"
            else []
        )
        for name in names:
            try:
                source = mission.source_from_run(run, name)
                profile = mission.new_profile(source)
                options.append(
                    {
                        "run_id": run["id"],
                        "model": source["model"],
                        "kind": kind,
                        "owner_id": run["owner"]["id"],
                        "owner_name": run["owner"].get("name", ""),
                        "name": run["analysis_name"],
                        "created_at": run["created_at"],
                        "unit": source["unit"],
                        "channels": mission.channels(source),
                        "profile": profile,
                    }
                )
            except (ValueError, KeyError):
                continue
    return {"sources": options}


def validate_profile(profile) -> dict[str, Any]:
    if not isinstance(profile, dict):
        raise ValueError("Create or choose a mission profile.")
    for key, limit in [("id", 100), ("name", 100), ("unit", 40)]:
        if (
            not isinstance(profile.get(key), str)
            or not profile[key].strip()
            or len(profile[key]) > limit
        ):
            raise ValueError("Enter a valid profile " + key + ".")
    if type(profile.get("revision")) is not int or profile["revision"] < 1:
        raise ValueError("A profile revision is required.")
    channels = profile.get("channels")
    rows = profile.get("rows")
    if (
        not isinstance(channels, list)
        or len(channels) > 12
        or any(not isinstance(c, dict) for c in channels)
    ):
        raise ValueError("Use at most 12 physical channels.")
    names = set()
    for c in channels:
        kind = c.get("type")
        if (
            kind not in COLUMN_TYPES
            or c.get("unit") not in COLUMN_TYPES[kind]
            or not isinstance(c.get("name"), str)
            or not c["name"].strip()
            or len(c["name"]) > 80
            or c["name"].casefold() in names
        ):
            raise ValueError("Use distinct channel names and compatible physical units.")
        names.add(c["name"].casefold())
        if c.get("role") not in {"stress", "stress2", "minimum", "maximum", "frequency"}:
            raise ValueError("Choose a supported physical channel role.")
    if not isinstance(rows, list) or len(rows) > 500 or any(not isinstance(r, dict) for r in rows):
        raise ValueError("Use at most 500 mission blocks.")
    return deepcopy(profile)


def profile_operation(request) -> dict[str, Any]:
    p = validate_profile(request["profile"])
    action = request.get("operation")
    if action == "add":
        p = add_column(
            p,
            request["kind"],
            request["unit"],
            request["name"],
            request.get("role", "stress"),
            request.get("custom_unit", ""),
        )
    elif action == "remove":
        p = remove_column(p, request["index"])
    elif action == "time_unit":
        target = request["unit"]
        factor = mission.time_factor(p["unit"], target)
        for row in p["rows"]:
            row["Duration"] = float(
                f"{mission.number(row['Duration'], 'Block duration') * factor:.15g}"
            )
        p["unit"] = target
    elif action == "channel_unit":
        index, target = request["index"], request["unit"]
        if type(index) is not int or not 0 <= index < len(p["channels"]):
            raise ValueError("Choose an existing channel.")
        channel = p["channels"][index]
        if target not in COLUMN_TYPES[channel["type"]]:
            raise ValueError("Choose a compatible channel unit.")
        for row in p["rows"]:
            key = "Stress" + str(index + 1)
            row[key] = float(
                convert_stress(
                    mission.number(row[key], channel["name"], -1e6), channel["unit"], target
                )
            )
            row[key] = float(f"{row[key]:.15g}")
        channel["unit"] = target
    elif action != "validate":
        raise ValueError("Unsupported profile operation.")
    return {"profile": p}


def evaluate(request):
    supplied = deepcopy(request.get("settings", {}))
    if not isinstance(supplied, dict):
        raise ValueError("Unsupported mission settings.")
    # Preserve the early operating-time-only web format.
    if "blocks" in supplied:
        p = configuration()["values"]["profile"]
        p.update(rows=supplied.pop("blocks"), unit=supplied.get("unit", "hours"))
        supplied["profile"] = p
    if set(supplied) - set(configuration()["values"]):
        raise ValueError("Unsupported mission settings.")
    settings: dict[str, Any] = {**configuration()["values"], **supplied}
    dependencies = request.get("dependencies", {})
    if not isinstance(dependencies, dict) or set(dependencies) != {"source"}:
        raise ValueError("Choose a saved mission model.")
    ref = dependencies["source"]
    if not isinstance(ref, dict):
        raise ValueError("Choose a saved model reference.")
    source_run = next((r for r in request.get("sources", []) if r["id"] == ref.get("run_id")), None)
    if not source_run:
        raise ValueError("The saved mission model is unavailable.")
    if (
        source_run["owner"]["kind"] == "part"
        and source_run["owner"]["id"] != request["owner"]["id"]
    ):
        raise ValueError("Choose a saved model belonging to this Part.")
    settings["mission_source"] = mission.source_from_run(source_run, ref.get("model"))
    settings["profile"] = validate_profile(settings["profile"])
    if settings["profile"].get("draft"):
        if not settings["profile"]["id"].startswith("draft-"):
            settings["profile"]["id"] = "draft-" + settings["profile"]["id"][:90]
        if not settings["profile"]["name"].endswith(" (unsaved draft)"):
            settings["profile"]["name"] = settings["profile"]["name"][:84] + " (unsaved draft)"
    settings["unit"] = settings["profile"]["unit"]
    settings["confidence"] = mission.number(settings["confidence"], "Confidence", 0.01, 99.99)
    if type(settings["show_ci"]) is not bool or settings["plot_view"] not in [
        "Prediction",
        "Profile",
    ]:
        raise ValueError("Choose a supported mission chart.")
    result = mission.calculate(settings)
    packed = pack(result)
    packed["fits"] = {}
    packed["profile_table"] = table(mission.profile_frame(result.profile))
    packed["scheduled_blocks"] = table(mission.block_frame(result))
    figure = (
        mission.profile_chart(result)
        if settings["plot_view"] == "Profile"
        else mission.chart(result, settings["show_ci"])
    )
    return settings, packed, mission.NOTES, json.loads(figure.to_json())
