"""Repairable histories, all growth methods, original diagnostics and projections."""

import json
from copy import deepcopy
from math import isfinite
from typing import Any

import repairable
import repairable_diagnostics
import repairable_methods
from snapshots import pack, table


def configuration():
    return {
        "values": {
            **deepcopy(repairable.SETTINGS),
            **deepcopy(repairable.VIEW),
            "rows": repairable.example().to_dict("records"),
        },
        "methods": repairable_methods.METHODS,
        "plots": repairable_methods.PLOTS,
        "diagnostic_views": repairable_diagnostics.VIEWS,
        "units": ["hours", "cycles", "days", "months", "years", "minutes", "seconds"],
    }


def evaluate(request):
    config = configuration()
    supplied = request.get("settings", {})
    if not isinstance(supplied, dict) or set(supplied) - set(config["values"]):
        raise ValueError("Unsupported repairable-system settings.")
    if request.get("dependencies"):
        raise ValueError("Repairable histories do not accept fitted model substitutes.")
    settings: dict[str, Any] = {**deepcopy(config["values"]), **deepcopy(supplied)}
    for key, default in config["values"].items():
        value = settings[key]
        if isinstance(default, bool):
            if type(value) is not bool:
                raise ValueError(f"{key}: choose on or off.")
        elif isinstance(default, (int, float)):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not isfinite(value)
            ):
                raise ValueError(f"{key}: enter a finite number.")
        elif isinstance(default, str) and (
            not isinstance(value, str) or not value.strip() or len(value) > 200
        ):
            raise ValueError(f"{key}: enter supported text.")
    for key, choices in [
        ("growth_method", config["methods"]),
        ("plot_view", config["plots"]),
        ("unit", config["units"]),
        ("target_kind", ["Instantaneous", "Cumulative"]),
    ]:
        if settings[key] not in choices:
            raise ValueError(f"{key}: choose a supported option.")
    rows = settings["rows"]
    if (
        not isinstance(rows, list)
        or not 1 <= len(rows) <= 10000
        or any(not isinstance(row, dict) for row in rows)
    ):
        raise ValueError("Provide 1–10,000 history rows.")
    result = repairable.analyze(
        repairable.data_frame(rows),
        settings["confidence"],
        settings["growth_method"],
        settings["history_scope"],
    )
    packed = pack(result)
    packed.setdefault("fits", {})
    if result.model is not None:
        model = result.model
        intensity = float(
            repairable.predictions(model, [model["reference"]], result.confidence, intensity=True)[
                0
            ][0]
        )
        packed["latest_intensity"] = intensity if isfinite(intensity) else None
        packed["latest_mtbf"] = 1 / intensity if intensity > 0 and isfinite(intensity) else None
    counts, events, notes = repairable_diagnostics.tables(result, settings["diagnostic_system"])
    packed["diagnostic_counts"] = table(counts)
    packed["diagnostic_events"] = table(events)
    packed["notices"] += notes
    if settings["target_enabled"]:
        packed["mtbf_target"] = repairable_methods.target_plan(
            result, settings["target_mtbf"], settings["target_kind"]
        )
    view = {key: settings[key] for key in repairable.VIEW}
    figure = repairable.chart(result, unit=settings["unit"], **view)
    return (
        settings,
        packed,
        repairable.result_notes(result) + repairable_diagnostics.NOTES,
        json.loads(figure.to_json()),
    )
