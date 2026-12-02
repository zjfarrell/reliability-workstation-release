"""Saved model references and explicit handoffs; never refit or follow a source implicitly."""

import math
from copy import deepcopy


def reference(run, model, project_id=None):
    from result_records import evidence_record

    payload = run["result"]
    kind = payload.get("workspace", "life")
    if kind not in {"life", "alt"} or model not in payload.get("fits", {}):
        raise ValueError("Choose a saved Life Data or ALT model.")
    fit = payload["fits"][model]
    params = deepcopy(fit["parameters"])
    uncertainty = {k: v for k, v in params.items() if k.endswith("_SE") or k.startswith("Cov_")}
    conditions = {}
    if kind == "alt":
        for suffix in ("", "2"):
            for key in ("stress_type", "stress_unit", "stress_custom_unit"):
                if key + suffix in run["settings"]:
                    conditions[key + suffix] = run["settings"][key + suffix]
            if "use_stress" + suffix in run.get("view", {}):
                conditions["use_stress" + suffix] = run["view"]["use_stress" + suffix]
    stresses = []
    if kind == "alt":
        for row in run.get("data", []):
            pair = {k: row[k] for k in ("Stress", "Stress2") if k in row}
            if pair and pair not in stresses:
                stresses.append(pair)
    return {
        "schema": 1,
        **evidence_record(run),
        "build_provenance": deepcopy(payload.get("build_provenance", {"status": "Unspecified"})),
        "project_id": project_id,
        "analysis_id": run["analysis_id"],
        "run_id": run["id"],
        "analysis_name": run["analysis_name"],
        "saved_at": run["created_at"],
        "workspace": kind,
        "model": model,
        "unit": run["settings"]["unit"],
        "dataset_id": run.get("dataset_id"),
        "dataset_name": run.get("dataset_name", ""),
        "data_hash": run.get("data_hash"),
        "parameters": params,
        "conditions": conditions,
        "source_settings": deepcopy(run["settings"]),
        "source_view": deepcopy(run.get("view", {})),
        "tested_stresses": stresses,
        "method": fit.get("method", "MLE" if kind == "alt" else None),
        "uncertainty": {
            "parameters": uncertainty,
            "covariance": deepcopy(fit.get("covariance")),
            "parameter_order": deepcopy(fit.get("parameter_order")),
            "confidence": payload.get("confidence"),
        },
        "fit_fingerprint": run.get("fingerprint"),
    }


def key(ref):
    return ref["run_id"] + " / " + ref["model"]


def label(ref):
    return (
        f"{ref['analysis_name']} · {ref['model']} · {ref['unit']} · "
        f"{ref['saved_at'][:19].replace('T', ' ')} · {ref['run_id'][:8]}"
    )


def catalog(runs, project_id=None):
    """Models in the latest saved result per analysis mode, with immutable source identity."""
    refs = {}
    seen = set()
    from source_tracking import latest_runs

    runs = latest_runs(runs)
    for run in sorted(runs, key=lambda r: r["created_at"], reverse=True):
        for name in run["result"].get("fits", {}):
            identity = (run["analysis_id"], name)
            if identity in seen:
                continue
            try:
                ref = reference(run, name, project_id)
            except (ValueError, KeyError, TypeError):
                continue
            refs[key(ref)] = ref
            seen.add(identity)
    return refs


def maintenance_source(ref):
    """Adapter retains the original maintenance snapshot format for old projects."""
    if ref["workspace"] != "life" or ref["model"] != "Weibull":
        raise ValueError("Use a saved Life Data Weibull 2P fit.")
    p = ref["parameters"]
    if p.get("gamma", 0) != 0:
        raise ValueError("Use a two-parameter Weibull without a threshold.")
    for name, lo, hi in [("alpha", 1e-9, 1e15), ("beta", 0.1, 100.0)]:
        v = p[name]
        if (
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
            or not lo <= v <= hi
        ):
            raise ValueError(
                "Saved Weibull parameters are outside the supported maintenance range."
            )
    return {
        "run_id": ref["run_id"],
        "analysis_name": ref["analysis_name"],
        "saved_at": ref["saved_at"],
        "model": "Weibull 2P",
        "alpha": p["alpha"],
        "beta": p["beta"],
        "unit": ref["unit"],
        "data_hash": ref["data_hash"],
        "reference": deepcopy(ref),
    }


def source_reference(source, runs, project_id=None):
    if source.get("reference"):
        return deepcopy(source["reference"])
    # Read legacy pinned copies without rewriting their saved settings or fingerprint.
    run = next((r for r in runs if r["id"] == source.get("run_id")), None)
    if run is None:
        return None
    try:
        return reference(
            run,
            "Weibull" if source.get("model") == "Weibull 2P" else source.get("model", "Weibull"),
            project_id,
        )
    except (KeyError, ValueError, TypeError):
        return None


def duration_source(ref):
    """Adapt a shared reference to the existing zero-failure planner's pinned format."""
    p = ref["parameters"]
    kind = ref["workspace"]
    model = ref["model"]
    if kind == "life" and model == "Weibull":
        if p.get("gamma", 0) != 0:
            raise ValueError("Use a two-parameter Weibull model without a threshold.")
    elif kind == "alt":
        from alt import ALT_MODELS, DUAL_MODELS

        if model not in ALT_MODELS + DUAL_MODELS or not model.startswith("Weibull / "):
            raise ValueError("Select a Weibull ALT model.")
        if not ref.get("tested_stresses"):
            raise ValueError("Saved test stresses are required for ALT duration planning.")
    else:
        raise ValueError("Select a two-parameter Weibull or Weibull ALT fit.")
    beta = p.get("beta")
    if (
        isinstance(beta, bool)
        or not isinstance(beta, (int, float))
        or not math.isfinite(beta)
        or beta <= 0
    ):
        raise ValueError("Saved Weibull shape must be positive and finite.")
    return {
        "run_id": ref["run_id"],
        "analysis_name": ref["analysis_name"],
        "saved_at": ref["saved_at"],
        "model": model,
        "kind": kind,
        "parameters": deepcopy(p),
        "unit": ref["unit"],
        "settings": deepcopy(ref.get("source_settings", {})),
        "view": deepcopy(ref.get("source_view", {})),
        "data_hash": ref["data_hash"],
        "stresses": deepcopy(ref.get("tested_stresses", [])),
        "reference": deepcopy(ref),
    }


def duration_source_changes(settings, source, reset_conditions=False):
    """Apply a chosen source without reinterpreting time or stress values in new units."""
    result = deepcopy(settings)
    notes = []
    if result["unit"] != source["unit"]:
        result.update(mission=None, duration_time=None)
        notes.append("Time unit changes: enter the mission and any specified test duration again.")
    previous = settings.get("duration_source")
    from stress_units import CUSTOM, infer_type

    def stress_identity(s):
        values = []
        for suffix in ("", "2"):
            unit = s.get("stress_unit" + suffix)
            if unit is not None:
                values.append(
                    (
                        unit,
                        s.get("stress_type" + suffix, infer_type(unit)),
                        s.get("stress_custom_unit" + suffix, "").strip() if unit == CUSTOM else "",
                        s.get("stress_name" + suffix, "") if unit == CUSTOM else "",
                    )
                )
        return values

    compatible = (
        previous
        and previous["kind"] == source["kind"]
        and stress_identity(previous["settings"]) == stress_identity(source["settings"])
    )
    if source["kind"] == "alt":
        if reset_conditions or not compatible:
            for suffix in ("", "2"):
                result["duration_use_stress" + suffix] = float(
                    source["view"].get("use_stress" + suffix, 25.0)
                )
                result["duration_test_stress" + suffix] = float(
                    source["stresses"][0].get("Stress" + suffix, 25.0)
                )
            notes.append(
                "Use and test stresses reset to the saved use condition and first tested stress pair."
            )
        else:
            notes.append("Your plan’s use and test stresses are retained.")
        if result["conditions"] == "Normal use":
            result["conditions"] = "Constant stress"
    result.update(
        duration_source=deepcopy(source), duration_source_mode="Saved analysis", unit=source["unit"]
    )
    return result, notes


def newer_reference(ref, runs):
    """Ignore presentation-only snapshots; return only a changed, newer model."""
    candidates = [
        r
        for r in runs
        if r["analysis_id"] == ref["analysis_id"]
        and r["created_at"] > ref["saved_at"]
        and r["result"].get("workspace", "life") == ref["workspace"]
    ]
    if not candidates:
        return None
    latest = max(candidates, key=lambda r: r["created_at"])
    if ref["model"] not in latest["result"].get("fits", {}):
        return None
    other = reference(latest, ref["model"], ref.get("project_id"))
    fields = ("model", "unit", "parameters", "conditions", "data_hash", "method", "uncertainty")
    return other if any(other[k] != ref.get(k) for k in fields) else None


def _new_handoff(doc, ref, kind, suffix, dataset_name):
    from projects import identifier, new_analysis

    if ref.get("project_id") and ref["project_id"] != doc["id"]:
        raise ValueError("Choose a model from this project.")
    result = deepcopy(doc)
    data_id = identifier()
    result["datasets"].append({"id": data_id, "name": dataset_name, "workspace": kind, "rows": []})
    analysis = new_analysis(data_id, ref["analysis_name"] + " · " + suffix, kind)
    from organization import inherit

    inherit(doc, analysis, ref["analysis_id"])
    existing = {a["name"] for a in result["analyses"]}
    base = analysis["name"]
    n = 2
    while analysis["name"] in existing:
        analysis["name"] = base + f" ({n})"
        n += 1
    result["analyses"].append(analysis)
    result["active_analysis"] = analysis["id"]
    return result, analysis


def create_maintenance(doc, ref):
    source = maintenance_source(ref)
    result, analysis = _new_handoff(
        doc, ref, "maintenance", "maintenance", "Maintenance specification"
    )
    analysis["settings"].update(
        maintenance_source=source, unit=ref["unit"], current_interval=source["alpha"]
    )
    return result


def create_duration(doc, ref):
    source = duration_source(ref)
    result, analysis = _new_handoff(doc, ref, "planning", "duration plan", "Test specification")
    analysis["settings"], _ = duration_source_changes(
        analysis["settings"], source, reset_conditions=True
    )
    analysis["settings"].update(mode="Plan test duration", mission=None)
    analysis["view"].update(selected="Weibull zero-failure", plot_view="Units vs duration")
    return result


WORKSPACES = {
    "system": "System reliability",
    "life": "Life Data",
    "alt": "ALT · one stress",
    "alt_dual": "ALT · two stresses",
    "mission": "Mission profiles",
    "planning": "Test planning",
    "repairable": "Repairable systems",
    "maintenance": "Maintenance",
    "explorer": "Distribution explorer",
    "stress_strength": "Stress–Strength",
    "physics": "Stress-life",
    "physics_strain": "Strain-life",
    "physics_crack": "Crack growth",
    "physics_mechanism": "Mechanism models",
}


def overview_rows(doc, runs):
    from data_assets import KINDS, analysis_fingerprint
    from projects import fingerprint

    by_id = {r["id"]: r for r in runs}
    data = {d["id"]: d for d in doc["datasets"]}
    rows = []
    for a in doc["analyses"]:
        kind = a.get("workspace", "life")
        d = data[a["dataset_id"]]
        run = by_id.get(a.get("last_run_id"))
        inputs = d["rows"] if kind in {"life", "alt", "alt_dual", "repairable"} else []
        current_key = (
            analysis_fingerprint(d, a["settings"])
            if kind in KINDS
            else fingerprint(inputs, a["settings"])
        )
        status = (
            "Draft"
            if run is None
            else "Saved result"
            if run["fingerprint"] == current_key
            else "Inputs changed"
        )
        settings = a["settings"]
        if kind == "maintenance":
            sources = [
                settings.get(
                    "maintenance_source"
                    if settings.get("maintenance_policy", "Age replacement") == "Age replacement"
                    else "minimal_source"
                )
            ]
        elif kind == "planning":
            sources = (
                [settings.get("duration_source")]
                if settings.get("mode") == "Plan test duration"
                else []
            )
        else:
            sources = [
                v for k, v in settings.items() if k.endswith("_source") and isinstance(v, dict)
            ]
        source_labels = []
        source_statuses = []
        for source in sources:
            if not source or not all(k in source for k in ("run_id", "analysis_name", "model")):
                continue
            source_labels.append(source["analysis_name"] + " · " + source["model"])
            from source_tracking import source_status

            destination = (
                "minimal"
                if kind == "maintenance"
                and settings.get("maintenance_policy", "Age replacement") != "Age replacement"
                else "duration"
                if kind == "planning"
                else kind
            )
            source_statuses.append(source_status(source, runs, doc, destination)["message"])
        if (
            kind == "planning"
            and settings.get("mission_profile_source")
            and settings.get("mode") in {"Plan a test", "Evaluate a test"}
        ):
            mission = settings["mission_profile_source"]
            source_labels.append(mission["analysis_name"] + " · " + mission["profile"]["name"])
            source_statuses.append(
                "Pinned mission · profile version " + str(mission["profile"]["revision"])
            )
        rows.append(
            {
                "Analysis": a["name"],
                "Type": WORKSPACES.get(kind, kind),
                "Dataset": d["name"],
                "Result": status,
                "Source": "; ".join(source_labels),
                "Source status": "; ".join(source_statuses),
            }
        )
    return rows
