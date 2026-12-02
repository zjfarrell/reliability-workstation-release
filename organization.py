"""Ownership, system identity, and lossless migration of project organization."""

from copy import deepcopy

from projects import identifier, new_analysis


def owner_key(record):
    if record.get("part_id"):
        return "part:" + record["part_id"]
    if record.get("system_id"):
        return "system:" + record["system_id"]
    return None


def owners(doc):
    return {
        kind + ":" + item["id"]: item
        for kind, collection in [("part", "parts"), ("system", "systems")]
        for item in doc.get(collection, [])
    }


def owner_label(doc, key):
    item = owners(doc).get(key)
    if not item:
        return "Needs assignment"
    kind = key.split(":")[0].title()
    return kind + " · " + item["name"] + (" · " + item["number"] if item.get("number") else "")


def assign(doc, record, key):
    if key not in owners(doc):
        raise ValueError("Choose a Part or System in this project.")
    kind, identity = key.split(":", 1)
    if record.get("workspace") == "system" and kind != "system":
        raise ValueError("A System Reliability analysis must belong to a System.")
    record.pop("part_id", None)
    record.pop("system_id", None)
    record[kind + "_id"] = identity


def inherit(doc, record, source_id=None):
    """Derived work describes its source's owner; never guess from model names."""
    source = next(
        (a for a in doc["analyses"] if a["id"] == (source_id or doc.get("active_analysis"))), {}
    )
    key = owner_key(source)
    if key in owners(doc):
        assign(doc, record, key)
    elif doc.get("organization_version"):
        raise ValueError(
            "Assign the source analysis to a Part or System before creating linked work."
        )
    return record


def owner_snapshot(doc, record):
    key = owner_key(record)
    if key not in owners(doc):
        return None
    item = owners(doc)[key]
    return {
        "kind": key.split(":")[0],
        "id": item["id"],
        "name": item["name"],
        "number": item.get("number", ""),
        "revision": item.get("revision", ""),
    }


def migrate(doc):
    """Add identities, not invented associations. Existing snapshots stay intact."""
    doc.setdefault("parts", [])
    doc.setdefault("systems", [])
    for analysis in doc["analyses"]:
        if analysis.get("workspace") != "system":
            continue
        system = next((s for s in doc["systems"] if s.get("analysis_id") == analysis["id"]), None)
        if system is None:
            # Deterministic even when loading an older autosave or archive again.
            system = {
                "id": "system-" + analysis["id"],
                "name": analysis["name"],
                "number": "",
                "revision": "",
                "description": "",
                "analysis_id": analysis["id"],
            }
            doc["systems"].append(system)
        assign(doc, analysis, "system:" + system["id"])
    # A profile with existing ownership keeps it, even when reused by other items.
    for profile in doc.get("profiles", []):
        if owner_key(profile):
            continue
        users = [
            a
            for a in doc["analyses"]
            if (a["settings"].get("profile") or {}).get("id") == profile["id"]
        ]
        keys = {owner_key(a) for a in users}
        if len(keys) == 1 and next(iter(keys)) in owners(doc):
            assign(doc, profile, next(iter(keys)))
    doc["organization_version"] = 1
    return doc


def create_system(doc, name, number="", revision=""):
    if not name.strip():
        raise ValueError("Enter a system name.")
    system = {
        "id": identifier(),
        "name": name.strip(),
        "number": number.strip(),
        "revision": revision.strip(),
        "description": "",
    }
    dataset_id = identifier()
    analysis = new_analysis(dataset_id, name.strip() + " · reliability", "system")
    analysis["system_id"] = system["id"]
    analysis["settings"]["tree"]["name"] = name.strip()
    system["analysis_id"] = analysis["id"]
    doc.setdefault("systems", []).append(system)
    doc["datasets"].append(
        {"id": dataset_id, "name": name.strip() + " diagram", "workspace": "system", "rows": []}
    )
    doc["analyses"].append(analysis)
    return system


def create_owned_analysis(doc, key, name, workspace, dataset_id=None):
    if not name.strip():
        raise ValueError("Enter an analysis name.")
    if key not in owners(doc):
        raise ValueError("Choose a Part or System first.")
    if workspace == "system":
        if not key.startswith("system:"):
            raise ValueError("Choose a System to edit its reliability diagram.")
        return next(a for a in doc["analyses"] if a["id"] == owners(doc)[key]["analysis_id"])
    if dataset_id is None:
        dataset_id = identifier()
        doc["datasets"].append(
            {"id": dataset_id, "name": name.strip() + " data", "workspace": workspace, "rows": []}
        )
    elif not any(
        d["id"] == dataset_id and d.get("workspace", "life") == workspace for d in doc["datasets"]
    ):
        raise ValueError("Choose a compatible dataset in this project.")
    analysis = new_analysis(dataset_id, name.strip(), workspace)
    assign(doc, analysis, key)
    if workspace == "mission":
        from mission_workspace import new_profile

        profile = new_profile(name=name.strip())
        assign(doc, profile, key)
        doc.setdefault("profiles", []).append(profile)
        analysis["settings"].update(profile=deepcopy(profile), unit=profile["unit"])
    doc["analyses"].append(analysis)
    return analysis


def unassigned(doc):
    valid = owners(doc)
    return [("analysis", a) for a in doc["analyses"] if owner_key(a) not in valid] + [
        ("profile", p) for p in doc.get("profiles", []) if owner_key(p) not in valid
    ]


def empty_project(name):
    return {
        "schema": 1,
        "organization_version": 1,
        "id": identifier(),
        "name": name.strip() or "Untitled project",
        "active_analysis": None,
        "parts": [],
        "systems": [],
        "analyses": [],
        "datasets": [],
        "profiles": [],
    }
