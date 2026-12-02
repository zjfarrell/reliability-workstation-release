"""Project-owned observations, unit declarations, and explicit analysis handoffs."""

from copy import deepcopy

import pandas as pd

from projects import fingerprint, frame_rows, identifier, new_analysis

KINDS = {
    "life": "Life data",
    "alt": "ALT · one stress",
    "alt_dual": "ALT · two stresses",
    "repairable": "Repairable histories",
}
TIME_UNITS = ["hours", "cycles", "days", "months", "years"]


def columns(kind):
    return (
        ["System", "Time", "Status"]
        if kind == "repairable"
        else ["Time", "Status", "Count"]
        + (["Stress"] if kind in {"alt", "alt_dual"} else [])
        + (["Stress2"] if kind == "alt_dual" else [])
    )


def consumers(doc, dataset_id):
    for a in doc["analyses"]:
        if a["dataset_id"] == dataset_id:
            yield a, a.get("workspace", "life"), a
        for group in ("alt_modes", "repairable_modes", "physics_modes"):
            for kind, mode in a.get(group, {}).items():
                if kind != a.get("workspace") and mode["dataset_id"] == dataset_id:
                    yield a, kind, mode


def metadata_from_settings(kind, settings):
    keys = ["unit"]
    for suffix in ["", "2"] if kind == "alt_dual" else [""] if kind == "alt" else []:
        keys += [
            k + suffix for k in ("stress_type", "stress_unit", "stress_name", "stress_custom_unit")
        ]
    defaults = new_analysis("", workspace=kind)["settings"]
    return {k: deepcopy(settings.get(k, defaults.get(k, ""))) for k in keys}


def metadata(doc, dataset):
    if dataset.get("metadata"):
        return deepcopy(dataset["metadata"]), False
    candidates = [
        metadata_from_settings(kind, mode["settings"])
        for _, kind, mode in consumers(doc, dataset["id"])
    ]
    value = (
        candidates[0]
        if candidates
        else metadata_from_settings(dataset.get("workspace", "life"), {})
    )
    return value, any(m != value for m in candidates[1:])


def new_dataset(name, kind):
    if kind not in KINDS or not name.strip():
        raise ValueError("Enter a dataset name and choose a supported data type.")
    return {
        "id": identifier(),
        "name": name.strip(),
        "workspace": kind,
        "rows": [],
        "metadata": metadata_from_settings(kind, {}),
        "column_roles": {c: c for c in columns(kind)},
    }


def apply_metadata(analysis, dataset):
    if dataset.get("workspace", "life") in KINDS and dataset.get("metadata"):
        analysis["settings"].update(deepcopy(dataset["metadata"]))


def declare_metadata(doc, dataset_id, name, values):
    """Units describe the entered values. No numerical conversion is implied."""
    out = deepcopy(doc)
    d = next(d for d in out["datasets"] if d["id"] == dataset_id)
    kind = d.get("workspace", "life")
    if not name.strip() or values["unit"] not in TIME_UNITS + (
        ["fraction"] if kind == "life" else []
    ):
        raise ValueError("Enter a dataset name and a compatible time unit.")
    from stress_units import STRESS_TYPES

    for suffix in ["", "2"] if kind == "alt_dual" else [""] if kind == "alt" else []:
        if values["stress_unit" + suffix] not in STRESS_TYPES.get(
            values["stress_type" + suffix], []
        ):
            raise ValueError("Choose compatible stress units.")
        if (
            values["stress_type" + suffix] == "Custom"
            and not values["stress_custom_unit" + suffix].strip()
        ):
            raise ValueError("Enter a custom stress unit.")
    d.update(name=name.strip(), metadata=deepcopy(values))
    d.setdefault("column_roles", {c: c for c in columns(kind)})
    for _, _, mode in consumers(out, dataset_id):
        apply_metadata(mode, d)
    return out


def duplicate_dataset(doc, dataset_id):
    out = deepcopy(doc)
    d = deepcopy(next(d for d in doc["datasets"] if d["id"] == dataset_id))
    d.update(id=identifier(), name=d["name"] + " copy")
    values, conflict = metadata(doc, d | {"id": dataset_id})
    if conflict:
        raise ValueError("Resolve conflicting units with Save dataset details before duplicating.")
    d["metadata"] = values
    out["datasets"].append(d)
    return out, d["id"]


def start_analysis(doc, dataset_id, name):
    d = next(d for d in doc["datasets"] if d["id"] == dataset_id)
    values, conflict = metadata(doc, d)
    if conflict:
        raise ValueError(
            "Resolve conflicting units with Save dataset details before starting an analysis."
        )
    out = declare_metadata(doc, dataset_id, d["name"], values)
    a = new_analysis(
        dataset_id, name.strip() or d["name"] + " analysis", d.get("workspace", "life")
    )
    from organization import inherit

    inherit(doc, a)
    apply_metadata(a, next(d for d in out["datasets"] if d["id"] == dataset_id))
    out["analyses"].append(a)
    out["active_analysis"] = a["id"]
    return out


def table(dataset):
    kind = dataset.get("workspace", "life")
    frame = pd.DataFrame(dataset["rows"])
    if kind != "repairable" and "Count" not in frame:
        frame["Count"] = pd.Series(1, index=frame.index, dtype="int64")
    frame = frame.reindex(columns=columns(kind))
    if frame.empty:
        for c in frame:
            frame[c] = frame[c].astype(str if c in {"System", "Status"} else float)
    return frame


def edit_rows(rows, payload):
    data = pd.DataFrame(rows)
    for index, changes in payload.get("edited_rows", {}).items():
        for column, value in changes.items():
            data.loc[int(index), column] = value
    data = data.drop(index=payload.get("deleted_rows", []), errors="ignore")
    if payload.get("added_rows"):
        data = pd.concat([data, pd.DataFrame(payload["added_rows"])], ignore_index=True)
    return frame_rows(data)


def mapped_import(frame, kind, mapping):
    used = [v for v in mapping.values() if v is not None]
    if len(set(used)) != len(used):
        raise ValueError("Assign each source column to only one meaning.")
    if len(frame) > 10000:
        raise ValueError("Use at most 10,000 rows.")
    required = set(columns(kind)) - ({"Status", "Count"} if kind != "repairable" else set())
    if any(mapping.get(c) is None for c in required):
        raise ValueError("Map every required column.")
    data = pd.DataFrame(index=frame.index)
    for c in columns(kind):
        source = mapping.get(c)
        data[c] = frame[source] if source is not None else (1 if c == "Count" else "Failed")
        if c not in {"System", "Status"}:
            data[c] = data[c].map(
                lambda v: (
                    pd.to_numeric(v, errors="coerce")
                    if str(v).strip() == ""
                    else _number_or_original(v)
                )
            )
    if kind != "repairable":
        from analysis import STATUS

        data["Status"] = data.Status.map(lambda v: STATUS.get(str(v).strip().lower(), v))
    else:
        data["Status"] = data.Status.map(
            lambda v: {"failure": "Failure", "end": "End"}.get(str(v).strip().lower(), v)
        )
    return data


def _number_or_original(value):
    try:
        return float(value)
    except (ValueError, TypeError):
        return value


def validated_frame(dataset, values):
    kind = dataset.get("workspace", "life")
    frame = table(dataset)
    if kind == "repairable":
        from repairable import validate_data

        return validate_data(frame)
    if kind in {"alt", "alt_dual"}:
        from alt import validate_alt_data

        return validate_alt_data(frame, values["stress_unit"], values.get("stress_unit2"))
    from analysis import validate_data

    return validate_data(frame)


def analysis_fingerprint(dataset, settings):
    try:
        rows = frame_rows(validated_frame(dataset, settings))
    except (ValueError, TypeError):
        rows = dataset["rows"]
    return fingerprint(rows, settings)


def validation(dataset, values):
    try:
        validated_frame(dataset, values)
        return None
    except (ValueError, TypeError) as exc:
        return str(exc)


def dependencies(doc, dataset, runs):
    from result_records import evidence

    by_id = {r["id"]: r for r in runs}
    result = []
    for a, kind, mode in consumers(doc, dataset["id"]):
        run = by_id.get(mode.get("last_run_id"))
        status = (
            "Draft"
            if run is None
            else "Up to date"
            if run["fingerprint"] == analysis_fingerprint(dataset, mode["settings"])
            else "Needs update"
        )
        result.append(
            {
                "Analysis": a["name"],
                "Type": KINDS.get(kind, kind),
                "Result": status,
                "Evidence": "Not saved"
                if run is None
                else "Current"
                if evidence(dataset) == evidence(run)
                else "Evidence changed",
                "Draft": "Current" if mode is a else "Saved analysis mode",
            }
        )
    return result
