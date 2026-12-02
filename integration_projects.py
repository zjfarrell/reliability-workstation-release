"""Read-only migration of Streamlit projects, observation revisions and snapshots."""

import base64
import hashlib
import json
import sqlite3
from copy import deepcopy
from pathlib import Path
from typing import Any

from data_assets import metadata
from integration_artifacts import normalized_run
from organization import migrate, owner_snapshot


def reference_tree(tree):
    node = {k: deepcopy(v) for k, v in tree.items() if k not in {"source", "children"}}
    if tree.get("source"):
        source = tree["source"]
        node["reference"] = {"run_id": source["run_id"], "model": source["model"]}
    if "children" in tree:
        node["children"] = [reference_tree(child) for child in tree["children"]]
    return node


def dependencies(run):
    s = run["settings"]
    if run["workspace"] in {"system", "system_allocation"}:
        return {"tree": reference_tree(s["tree"])}
    refs = {}
    for key, field in [
        ("mission_source", "source"),
        ("duration_source", "source"),
        ("maintenance_source", "source"),
        ("mission_profile_source", "protocol"),
    ]:
        source = s.get(key)
        if isinstance(source, dict) and source.get("run_id"):
            refs[field] = {
                "run_id": source["run_id"],
                **({"model": source["model"]} if source.get("model") else {}),
            }
    req = run.get("allocation_requirement")
    if req:
        refs["allocation"] = {"run_id": req["allocation_run_id"], "group_id": req["group_id"]}
    return refs


def import_project(root, identity):
    root = Path(root)
    for path in sorted(root.glob("*/project.sqlite3")):
        if path.is_symlink() or path.parent.is_symlink():
            continue
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            connection.execute("BEGIN")
            row = connection.execute(
                "SELECT version,document FROM versions ORDER BY version DESC LIMIT 1"
            ).fetchone()
            if not row:
                continue
            document = json.loads(row[1])
            if document["id"] != identity:
                continue
            original = deepcopy(document)
            document = migrate(document)
            datasets = []
            for d in document["datasets"]:
                data = connection.execute(
                    "SELECT rows_json FROM datasets WHERE revision=?", (d.get("revision"),)
                ).fetchone()
                datasets.append(
                    {
                        **d,
                        "metadata": metadata(document, d)[0],
                        "source_revision": d.get("revision"),
                        "revision": 1,
                        "rows": json.loads(data[0]) if data else d.get("rows", []),
                        "owner_id": d.get("part_id") or d.get("system_id"),
                    }
                )
            analyses = [
                {**a, "revision": 1, "owner_id": a.get("part_id") or a.get("system_id")}
                for a in document["analyses"]
            ]
            for analysis in analyses:
                analysis["dependencies"] = dependencies(analysis)
                analysis["dataset_reference"] = {"id": analysis["dataset_id"], "revision": 1}
            by_id = {a["id"]: a for a in analyses}
            runs = []
            for (saved,) in connection.execute("SELECT snapshot FROM runs ORDER BY created_at"):
                run = json.loads(saved)
                run["workspace"] = run["result"].get("workspace", run.get("workspace", "life"))
                run = normalized_run(run)
                run["owner"] = (
                    run.get("owner")
                    or owner_snapshot(document, by_id.get(run["analysis_id"], {}))
                    or {"kind": "part", "id": "unassigned", "name": "Unassigned"}
                )
                run.update(
                    project_id=identity,
                    input_revision=0,
                    legacy_input_revision=run.get("input_revision"),
                    import_source_revision=row[0],
                )
                run["result"].setdefault("fits", {})
                run["result"].setdefault("notices", [])
                run["dependencies"] = dependencies(run)
                runs.append(run)
            derived = []
            for run in runs:
                if run["workspace"] != "system_comparison":
                    continue
                ids = []
                baseline = run["result"]["settings"]["baseline"]
                for design in run["result"]["designs"]:
                    rid = hashlib.sha256((run["id"] + ":" + design["id"]).encode()).hexdigest()[:32]
                    source: dict[str, Any] = {
                        **deepcopy(run),
                        "id": rid,
                        "analysis_id": design["id"],
                        "analysis_name": design["name"],
                        "workspace": "system",
                        "result": deepcopy(design["result"]),
                        "settings": {
                            "tree": design["tree"],
                            "unit": run["settings"]["unit"],
                            "confidence": run["settings"]["confidence"],
                            "models": [],
                        },
                        "view": {
                            "selected": "Independent system",
                            "mission": design["result"]["target"],
                            "horizon": design["result"]["horizon"],
                            "plot_view": "Survival",
                            "show_ci": True,
                        },
                        "derived_from_comparison": run["id"],
                    }
                    source["result"]["fits"] = {}
                    source["dependencies"] = dependencies(source)
                    source.pop("plot", None)
                    derived.append(source)
                    ids.append(rid)
                    if design["id"] == baseline:
                        run["settings"]["baseline"] = rid
                run["dependencies"] = {"designs": ids}
            runs += derived
            reports = []
            for rid, created, title, run_ids, html, pdf in connection.execute(
                "SELECT id,created_at,title,run_ids,html,pdf FROM reports ORDER BY created_at"
            ):
                for fmt, stored, mime in [
                    ("html", html, "text/html"),
                    ("pdf", pdf, "application/pdf"),
                ]:
                    content = stored.encode() if isinstance(stored, str) else bytes(stored)
                    reports.append(
                        {
                            "id": rid + "-" + fmt,
                            "created_at": created,
                            "title": title,
                            "run_ids": json.loads(run_ids),
                            "input_revision": 0,
                            "format": fmt,
                            "mime": mime,
                            "filename": title + "." + fmt,
                            "content": base64.b64encode(content).decode(),
                            "request_hash": hashlib.sha256(content).hexdigest(),
                            "options": {},
                        }
                    )
            project = {
                "id": identity,
                "name": document["name"],
                "parts": document["parts"],
                "systems": document["systems"],
                "fmea": {
                    "id": "fmea-" + identity,
                    "system_id": document["systems"][0]["id"] if document["systems"] else "",
                    "family_parts": {},
                    "design_parts": {},
                },
                "source": f"Imported Streamlit project at revision {row[0]}",
                "legacy_document": original,
                "datasets": datasets,
                "analyses": analyses,
                "profiles": [
                    {
                        **p,
                        "revision": int(p.get("revision", 1)),
                        "owner_id": p.get("part_id") or p.get("system_id"),
                        "draft": False,
                    }
                    for p in document.get("profiles", [])
                ],
            }
            return {"project": project, "runs": runs, "reports": reports}
        finally:
            connection.close()
    raise ValueError("Existing project not found.")


def import_archive(path):
    """Validate a Streamlit ZIP in temporary storage and return an independent copy."""
    import tempfile
    from uuid import uuid4

    from projects import ProjectStore, import_project_archive

    with tempfile.TemporaryDirectory(prefix="rw-streamlit-") as temporary:
        directory = import_project_archive(Path(path).read_bytes(), root=temporary)
        document, _, _ = ProjectStore(directory).load()
        result = import_project(temporary, document["id"])
        identity = uuid4().hex
        result["project"]["source"] = "Imported Streamlit ZIP · " + document["id"]
        result["project"]["id"] = identity
        for run in result["runs"]:
            run["source_project_id"] = run["project_id"]
            run["project_id"] = identity
        return result
