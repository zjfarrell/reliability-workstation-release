"""Report outlines and traceability derived from immutable result snapshots."""

from data_assets import KINDS, analysis_fingerprint
from projects import fingerprint
from source_tracking import analysis_mode, run_workspace, source_status

EXECUTIVE_FIELDS = ["Purpose", "Key results", "Conclusions", "Recommendations"]


def report_context(doc, selected, runs):
    by_id = {r["id"]: r for r in runs}
    analyses = {a["id"]: a for a in doc["analyses"]}
    datasets = {d["id"]: d for d in doc["datasets"]}
    result = {}
    for run in selected:
        notices = []
        trace = []
        seen = set()

        def visit(snapshot, relationship, *, seen=seen, trace=trace, notices=notices):
            rid = snapshot["id"]
            if rid in seen:
                return
            seen.add(rid)
            kind = run_workspace(snapshot)
            settings = snapshot["settings"]
            model = (
                snapshot.get("view", {}).get("selected") or snapshot["result"].get("method") or kind
            )
            trace.append(
                {
                    "Relationship": relationship,
                    "Analysis / asset": snapshot["analysis_name"],
                    "Model / version": str(model),
                    "Dataset": snapshot.get("dataset_name", ""),
                    "Saved run / asset ID": rid,
                    "Data version": snapshot.get("data_hash", ""),
                }
            )
            origin = analyses.get(snapshot["analysis_id"])
            is_comparison = snapshot["result"].get("workspace") == "system_comparison"
            is_allocation = snapshot["result"].get("workspace") == "system_allocation"
            if is_allocation:
                from allocation_methods import comparable_settings

                if (
                    not origin
                    or origin["settings"]["tree"] != snapshot["result"]["tree"]
                    or comparable_settings(origin.get("allocation_draft") or {})
                    != comparable_settings(snapshot["result"]["settings"])
                ):
                    notices.append(
                        "Allocation inputs changed or are unavailable; this report retains the saved targets."
                    )
            elif is_comparison:
                from system_comparison import design_inputs

                try:
                    current_designs = design_inputs(doc, [d["id"] for d in settings["designs"]])
                    if current_designs != settings["designs"]:
                        notices.append("Designs changed; this report retains the saved comparison.")
                except ValueError:
                    notices.append(
                        "A source design is unavailable; the saved comparison is retained."
                    )
            elif origin:
                mode = analysis_mode(origin, kind)
                d = datasets[mode["dataset_id"]]
                from result_records import evidence

                if kind in {"life", "alt", "alt_dual"} and evidence(d) != evidence(snapshot):
                    notices.append(
                        snapshot["analysis_name"]
                        + ": evidence changed; report retains the saved evidence record."
                    )
                current = (
                    analysis_fingerprint(d, mode["settings"])
                    if mode.get("workspace", "life") in KINDS
                    else fingerprint([], mode["settings"])
                )
                if current != snapshot["fingerprint"]:
                    notices.append(
                        snapshot["analysis_name"] + ": inputs changed since this saved result."
                    )
                elif (latest_run := by_id.get(mode.get("last_run_id"))) and latest_run[
                    "created_at"
                ] > snapshot["created_at"]:
                    notices.append(
                        snapshot["analysis_name"] + ": a newer saved result is available."
                    )
            else:
                notices.append(
                    snapshot["analysis_name"]
                    + ": source analysis is unavailable; saved results are retained."
                )
            allocated = snapshot.get("allocation_requirement")
            if allocated:
                ancestor = by_id.get(allocated["allocation_run_id"])
                if ancestor:
                    visit(ancestor, "Allocated requirement")
                else:
                    notices.append(
                        "The allocation run is unavailable; the pinned part requirement is retained."
                    )
            profile = settings.get("profile")
            protocol = settings.get("mission_profile_source")
            if protocol:
                profile = protocol.get("profile")
                ancestor = by_id.get(protocol.get("run_id"))
                if ancestor:
                    visit(ancestor, "Mission source")
                elif protocol.get("run_id"):
                    notices.append(
                        "Mission source run "
                        + protocol["run_id"]
                        + " is unavailable; the saved protocol is retained."
                    )
            if profile:
                trace.append(
                    {
                        "Relationship": "Mission profile",
                        "Analysis / asset": profile["name"],
                        "Model / version": "Version " + str(profile["revision"]),
                        "Dataset": "",
                        "Saved run / asset ID": profile["id"],
                        "Data version": "",
                    }
                )
                latest = next(
                    (p for p in doc.get("profiles", []) if p["id"] == profile["id"]), None
                )
                if latest and latest["revision"] != profile["revision"]:
                    notices.append(
                        profile["name"]
                        + ": newer profile version available; report uses version "
                        + str(profile["revision"])
                        + "."
                    )
                elif latest is None:
                    notices.append(
                        profile["name"]
                        + ": profile is unavailable in the project; the saved version is retained."
                    )
            linked_sources = list(settings.items())
            if kind == "system":
                from system_reliability import walk

                trees = (
                    [d["tree"] for d in settings["designs"]]
                    if is_comparison
                    else [settings["tree"]]
                )
                for node in (node for tree in trees for node in walk(tree)):
                    if node["kind"] != "part" or not node.get("source"):
                        continue
                    source = node["source"]
                    part = next(
                        (p for p in doc.get("parts", []) if p["id"] == node.get("part_id")), None
                    )
                    if part and part.get("model") != source:
                        notices.append(
                            node["name"]
                            + ": the Part has a different selected model; this report uses the saved instance model."
                        )
                    linked_sources.append((node["name"] + "_source", source))
            for field, source in linked_sources:
                if (
                    not field.endswith("_source")
                    or not isinstance(source, dict)
                    or "run_id" not in source
                    or field == "mission_profile_source"
                ):
                    continue
                # Ignore inactive planning and maintenance modes.
                if kind == "planning" and (
                    field != "duration_source" or settings.get("mode") != "Plan test duration"
                ):
                    continue
                if kind == "maintenance" and field != (
                    "maintenance_source"
                    if settings.get("maintenance_policy", "Age replacement") == "Age replacement"
                    else "minimal_source"
                ):
                    continue
                destination = (
                    "mission"
                    if kind == "system"
                    else "minimal"
                    if field == "minimal_source"
                    else "duration"
                    if field == "duration_source"
                    else kind
                )
                status = source_status(source, runs, doc, destination)
                if status["message"] != "Pinned saved fit":
                    notices.append(source["analysis_name"] + ": " + status["message"] + ".")
                ancestor = by_id.get(source["run_id"])
                if ancestor:
                    visit(
                        ancestor,
                        field.removesuffix("_source").replace("_", " ").title() + " source",
                    )
                    # A saved source can pin a different model than the source run's displayed model.
                    trace.append(
                        {
                            "Relationship": "Pinned model",
                            "Analysis / asset": source["analysis_name"],
                            "Model / version": source["model"],
                            "Dataset": ancestor.get("dataset_name", ""),
                            "Saved run / asset ID": source["run_id"],
                            "Data version": source.get("data_hash", ""),
                        }
                    )
                else:
                    trace.append(
                        {
                            "Relationship": "Pinned model (run unavailable)",
                            "Analysis / asset": source["analysis_name"],
                            "Model / version": source["model"],
                            "Dataset": "",
                            "Saved run / asset ID": source["run_id"],
                            "Data version": source.get("data_hash", ""),
                        }
                    )

        visit(run, "Reported result")
        result[run["id"]] = {"notices": list(dict.fromkeys(notices)), "trace": trace}
    return result


def move_run(order, run_id, direction):
    result = list(order)
    index = result.index(run_id)
    target = index + direction
    if 0 <= target < len(result):
        result[index], result[target] = result[target], result[index]
    return result
