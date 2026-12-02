"""Atomic, explicit conversion of shared observations and dimensioned controls."""

import math
from copy import deepcopy

import pandas as pd

from data_assets import consumers, declare_metadata, metadata
from projects import frame_rows, now
from stress_units import convert_stress

HOURS = {"hours": 1.0, "days": 24.0, "months": 365.25 * 24 / 12, "years": 365.25 * 24}


def time_factor(source, target):
    if source == target:
        return 1.0
    if source not in HOURS or target not in HOURS:
        raise ValueError(
            "Only calendar time units can be converted. Cycles and fractions need a model."
        )
    return HOURS[source] / HOURS[target]


def converted(value, transform):
    if value is None:
        return None
    try:
        number = float(value)
        result = float(transform(number))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Fix nonnumeric values before converting units.") from exc
    if isinstance(value, bool) or not math.isfinite(number) or not math.isfinite(result):
        raise ValueError("Conversion requires finite numeric values.")
    return result


def convert_dataset(doc, dataset_id, name, values):
    """Return a converted draft; never modify the caller or saved results."""
    original = next(d for d in doc["datasets"] if d["id"] == dataset_id)
    before, conflict = metadata(doc, original)
    if conflict:
        raise ValueError("Resolve conflicting unit labels before converting values.")
    out = declare_metadata(doc, dataset_id, name, values)
    target = next(d for d in out["datasets"] if d["id"] == dataset_id)
    factor = time_factor(before["unit"], values["unit"])
    transforms = {}
    if before["unit"] != values["unit"]:
        transforms["Time"] = lambda value: value * factor
    for suffix in ("", "2"):
        key = "stress_unit" + suffix
        if key not in before:
            continue
        if before["stress_type" + suffix] != values["stress_type" + suffix] or (
            before["stress_type" + suffix] == "Custom"
            and before.get("stress_custom_unit" + suffix)
            != values.get("stress_custom_unit" + suffix)
        ):
            raise ValueError("Conversion cannot change the stress meaning or a custom unit label.")
        if before[key] != values[key]:
            source, destination = before[key], values[key]
            transforms["Stress" + suffix] = lambda value, s=source, t=destination: convert_stress(
                value, s, t
            )
    if not transforms:
        raise ValueError("Choose a different compatible unit to convert.")
    for row in target["rows"]:
        for column, transform in transforms.items():
            if column in row:
                row[column] = converted(row[column], transform)
    # Use the same JSON precision as the dataset editor and saved fingerprints.
    target["rows"] = frame_rows(pd.DataFrame(target["rows"]))
    for _, _, mode in consumers(out, dataset_id):
        if "Time" in transforms:
            for container, keys in (
                (mode["settings"], ("normal_sigma",)),
                (mode["view"], ("mission", "target_mtbf")),
            ):
                for key in keys:
                    if key in container:
                        container[key] = converted(container[key], transforms["Time"])
            if "gof_result" in mode["view"]:
                mode["view"]["gof_result"] = None
        for suffix in ("", "2"):
            key = "use_stress" + suffix
            if "Stress" + suffix in transforms and key in mode["view"]:
                mode["view"][key] = converted(mode["view"][key], transforms["Stress" + suffix])
    target.setdefault("unit_changes", []).append(
        {"at": now(), "operation": "conversion", "from": deepcopy(before), "to": deepcopy(values)}
    )
    return out
