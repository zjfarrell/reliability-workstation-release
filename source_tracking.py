"""Resolve saved-source status and explicit updates across destination workflows.

Adapters preserve existing snapshot formats. Opening a project never migrates or
updates a pinned source; only an explicit destination action applies a candidate.
"""

from copy import deepcopy


def adapt(run, source, destination, original=None):
    if destination == "maintenance":
        from maintenance import source_from_run

        return source_from_run(run)
    if destination == "minimal":
        from minimal_repair import source_from_run

        return source_from_run(run)
    if destination == "duration":
        from model_library import duration_source, reference

        return duration_source(reference(run, source["model"]))
    if destination == "mission":
        from mission_workspace import source_from_run

        return source_from_run(run, source["model"])
    if destination == "stress_strength" and run["result"].get("workspace") == "explorer":
        from stress_strength import saved_sources

        scenario = source.get("scenario")
        if not scenario and original:
            # Old archives stored the scenario in the display name only.
            matches = [
                s["label"]
                for s in original["result"].get("scenarios", [])
                if source["analysis_name"] == original["analysis_name"] + " / " + s["label"]
            ]
            if len(matches) == 1:
                scenario = matches[0]
        if not scenario:
            raise ValueError("The original scenario could not be identified.")
        return saved_sources([run])[run["id"] + " / " + scenario]
    from explorer import source_from_run

    return source_from_run(run, source["model"])


def signature(source):
    """Compare model meaning, ignoring snapshot IDs and presentation-only saves."""
    if "payload" in source:
        p = source["payload"]
        kind = source["kind"]
        model = source["model"]
        if kind in {"life", "alt"}:
            fit = p["fits"][model]
            values = {
                k: fit.get(k) for k in ("parameters", "covariance", "parameter_order", "method")
            }
        elif kind == "repairable":
            values = p.get("model")
        else:
            values = next(d for d in p["designs"] if d["label"] == model)
        # Stress semantics affect profile mapping even with unchanged parameters.
        conditions = {k: v for k, v in source["settings"].items() if k.startswith("stress_")}
        return source["unit"], model, source.get("data_hash"), values, conditions
    ref = source.get("reference")
    if ref:
        return {
            k: ref.get(k)
            for k in (
                "model",
                "unit",
                "parameters",
                "conditions",
                "data_hash",
                "method",
                "uncertainty",
            )
        }
    return {
        k: source.get(k)
        for k in ("model", "unit", "parameters", "alpha", "beta", "data_hash", "history_scope")
    }


def source_status(source, runs, doc, destination):
    original = next((r for r in runs if r["id"] == source.get("run_id")), None)
    identity = (
        source.get("analysis_id")
        or (source.get("reference") or {}).get("analysis_id")
        or (original or {}).get("analysis_id")
    )
    origin = next((a for a in doc["analyses"] if a["id"] == identity), None)
    result = {
        "analysis_id": identity,
        "can_open": origin is not None,
        "workspace": run_workspace(original) if original else None,
        "candidate": None,
        "message": "Pinned saved fit",
        "dirty": False,
    }
    if original is None:
        result["message"] = "Source run unavailable · pinned values retained"
        return result
    if origin:
        origin = analysis_mode(origin, run_workspace(original))
        from data_assets import KINDS, analysis_fingerprint
        from projects import fingerprint

        dataset = next(d for d in doc["datasets"] if d["id"] == origin["dataset_id"])
        current = (
            analysis_fingerprint(dataset, origin["settings"])
            if origin.get("workspace", "life") in KINDS
            else fingerprint([], origin["settings"])
        )
        last = next((r for r in runs if r["id"] == origin.get("last_run_id")), None)
        result["dirty"] = last is None or current != last["fingerprint"]
    else:
        result["message"] = "Source analysis unavailable · pinned values retained"
    later = [
        r
        for r in runs
        if r["analysis_id"] == identity
        and r["created_at"] > source["saved_at"]
        and run_workspace(r) == run_workspace(original)
    ]
    if later:
        latest = max(later, key=lambda r: r["created_at"])
        try:
            # A workspace/method change must not substitute a different physical model.
            if latest["result"].get("workspace", "life") != original["result"].get(
                "workspace", "life"
            ):
                raise ValueError("Source model type changed.")
            candidate = adapt(latest, source, destination, original)
            before = adapt(original, source, destination, original)
            if signature(candidate) != signature(before):
                result.update(candidate=candidate, message="Newer fit available")
        except (ValueError, KeyError, TypeError, OverflowError):
            result["message"] = "Latest source result is incompatible · pinned values retained"
    if result["dirty"]:
        result["message"] += " · source inputs changed"
    return result


def updated_settings(settings, candidate, destination, prefix: str | None = None):
    result = deepcopy(settings)
    notes = []
    if destination == "duration":
        from model_library import duration_source_changes

        return duration_source_changes(settings, candidate)
    if destination in {"maintenance", "minimal"}:
        unit = "minimal_unit" if destination == "minimal" else "unit"
        interval = "minimal_interval" if destination == "minimal" else "current_interval"
        if settings[unit] != candidate["unit"]:
            result[interval] = candidate["alpha"]
            notes.append(
                "Units change; the replacement interval resets to the new characteristic age."
            )
        result[unit] = candidate["unit"]
        result["minimal_source" if destination == "minimal" else "maintenance_source"] = deepcopy(
            candidate
        )
        notes.append("Costs and policy settings are retained.")
    elif destination == "mission":
        from mission_workspace import mapped_rows, time_factor

        profile = settings.get("profile")
        if profile:
            target_unit = candidate["unit"]
            if candidate["kind"] == "physics_mechanism":
                from mission_profiles import context

                design = next(
                    d for d in candidate["payload"]["designs"] if d["label"] == candidate["model"]
                )
                if context(candidate["settings"])["thermal"] or design.get("fit"):
                    target_unit = "hours"
            time_factor(profile["unit"], target_unit)
            mapped_rows(profile, candidate)
        result["mission_source"] = deepcopy(candidate)
        notes.append("Profile, repetitions, and confidence level are retained.")
    else:
        if not prefix:
            raise ValueError("Choose which distribution to update before loading the source.")
        if settings["unit"] != candidate["unit"]:
            raise ValueError(
                "The new source uses "
                + candidate["unit"]
                + ". Review shared units before loading it; the other distributions and targets use "
                + settings["unit"]
                + "."
            )
        result[prefix + "_model"] = candidate["model"]
        result[prefix + "_parameters"][candidate["model"]] = deepcopy(candidate["parameters"])
        result[prefix + "_source"] = deepcopy(candidate)
        notes.append(
            "Replaces this copy’s parameters. Other distributions and analysis settings are retained."
        )
    return result, notes


def parameter_rows(source):
    if "parameters" in source:
        return source["parameters"]
    if "alpha" in source:
        return {k: source[k] for k in ("alpha", "beta")}
    p = source.get("payload", {})
    if source.get("kind") in {"life", "alt"}:
        return p["fits"][source["model"]]["parameters"]
    if source.get("kind") == "repairable":
        return {k: v for k, v in p.get("model", {}).items() if isinstance(v, (int, float, str))}
    if source.get("kind") == "physics_mechanism":
        d = next(d for d in p["designs"] if d["label"] == source["model"])
        fit = d.get("fit") or {}
        params = fit.get("parameters")
        if isinstance(params, list):
            return {row["Parameter"]: row["Estimate"] for row in params}
        return params or {k: v for k, v in d.items() if isinstance(v, (int, float, str))}
    return {}


def latest_runs(runs):
    seen = set()
    result = []
    for run in sorted(runs, key=lambda r: r["created_at"], reverse=True):
        identity = (run["analysis_id"], run_workspace(run))
        if identity not in seen:
            result.append(run)
            seen.add(identity)
    return result


def run_workspace(run):
    return run.get("workspace", run["result"].get("workspace", "life"))


def analysis_mode(analysis, workspace):
    if analysis.get("workspace", "life") == workspace:
        return analysis
    for group in ("alt_modes", "physics_modes", "repairable_modes"):
        if workspace in analysis.get(group, {}):
            return {**analysis, **analysis[group][workspace], "workspace": workspace}
    return analysis
