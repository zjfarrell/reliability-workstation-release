"""Edit mission-profile channels without reinterpreting existing column values."""

from copy import deepcopy

import pandas as pd

from stress_units import STRESS_TYPES

COLUMN_TYPES = {**STRESS_TYPES, "Frequency": ["cycles/hour"]}
RESERVED = {
    "block",
    "duration",
    "duty",
    "start",
    "end",
    "repeat",
    "index",
    "reliability",
    "lower ci",
    "upper ci",
    "operating exposure",
}


def add_column(profile, kind, unit, name="", role="stress", custom_unit=""):
    if kind not in COLUMN_TYPES or unit not in COLUMN_TYPES[kind]:
        raise ValueError("Choose a supported column type and unit.")
    name = name.strip() or kind
    reserved = RESERVED | {"duration (" + profile["unit"].casefold() + ")", "duty fraction"}
    if name.casefold() in reserved or (name.casefold().startswith("stress") and name[6:].isdigit()):
        raise ValueError("Choose a column name different from the required table fields.")
    if len(name) > 80 or any(c["name"].casefold() == name.casefold() for c in profile["channels"]):
        raise ValueError("Use a unique column name of at most 80 characters.")
    if len(profile["channels"]) >= 12:
        raise ValueError("Use at most 12 stress columns in a profile.")
    if kind == "Temperature" and role not in {"stress", "minimum", "maximum"}:
        raise ValueError("Choose operating, minimum, or maximum temperature.")
    if kind == "Custom" and not custom_unit.strip():
        raise ValueError("Enter the custom column unit.")
    out = deepcopy(profile)
    out["channels"].append(
        {
            "name": name,
            "type": kind,
            "unit": unit,
            "role": "frequency"
            if kind == "Frequency"
            else role
            if kind == "Temperature"
            else "stress",
            "custom_unit": custom_unit.strip() if kind == "Custom" else "",
        }
    )
    key = "Stress" + str(len(out["channels"]))
    for row in out["rows"]:
        row[key] = None  # Values must come from the user, not an invented stress.
    return out


def remove_column(profile, index):
    if not isinstance(index, int) or not 0 <= index < len(profile["channels"]):
        raise ValueError("Choose an existing stress column.")
    out = deepcopy(profile)
    old_columns = ["Stress" + str(i + 1) for i in range(len(profile["channels"]))]
    del out["channels"][index]
    for row in out["rows"]:
        values = [row.get(c) for i, c in enumerate(old_columns) if i != index]
        for c in old_columns:
            row.pop(c, None)
        row.update({"Stress" + str(i + 1): v for i, v in enumerate(values)})
    return out


def import_frame(profile, frame):
    """Accept displayed headers, plain names or legacy keys; never drop extras."""
    from mission_workspace import channel_label

    targets = {
        "Block": ["Block"],
        "Duration": ["Duration", "Duration (" + profile["unit"] + ")"],
        "Duty": ["Duty", "Duty fraction"],
    }
    targets.update(
        {
            "Stress" + str(i + 1): [channel_label(c), c["name"], "Stress" + str(i + 1)]
            for i, c in enumerate(profile["channels"])
        }
    )
    result = {}
    used = set()
    for target, aliases in targets.items():
        found = [name for name in dict.fromkeys(aliases) if name in frame.columns]
        if len(found) != 1 or found[0] in used:
            raise ValueError(
                "Include exactly one column for "
                + aliases[0]
                + ". Add any new stress columns using Add column first."
            )
        used.add(found[0])
        result[target] = frame[found[0]].tolist()
    extra = [str(c) for c in frame.columns if c not in used]
    if extra:
        raise ValueError(
            "Add these profile columns before importing: "
            + ", ".join(extra)
            + ". No columns were imported."
        )
    return pd.DataFrame(result)
