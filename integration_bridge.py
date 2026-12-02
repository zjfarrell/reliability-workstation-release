"""Private JSON bridge for the local TypeScript integration; no project writes."""

import argparse
import hashlib
import io
import json
import sqlite3
import sys
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


def calculate_life(request) -> dict[str, Any]:
    """Evaluate frozen Life Data inputs using the existing calculation and snapshot path."""
    from analysis import fit_models, validate_data
    from life_data import rows_frame
    from result_records import EVIDENCE_FIELDS, ORIGINS
    from snapshots import pack

    if not isinstance(request, dict) or request.get("schema") != 1:
        raise ValueError("Unsupported calculation request format.")
    for key in ["request_id", "project_id", "analysis_id", "dataset_id"]:
        if not isinstance(request.get(key), str) or not 1 <= len(request[key]) <= 128:
            raise ValueError(f"A valid {key} is required.")
    revision = request.get("input_revision")
    if type(revision) is not int or revision < 0:
        raise ValueError("An input revision is required.")
    owner = request.get("owner", {})
    if not isinstance(owner, dict) or owner.get("kind") not in {"part", "system"}:
        raise ValueError("A Part or System owner is required.")
    if not isinstance(owner.get("id"), str) or not owner["id"]:
        raise ValueError("An owner identity is required.")
    if isinstance(request.get("settings"), dict) and "rows" in request["settings"]:
        return calculate_full_life(request)
    rows = request.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
        raise ValueError("Provide 1–10,000 observation rows.")
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("Each observation must be a record.")
    settings = request.get("settings", {})
    if not isinstance(settings, dict) or set(settings) - {"models", "confidence", "unit"}:
        raise ValueError("Unsupported Life Data settings.")
    models = settings.get("models", ["Weibull"])
    if not isinstance(models, list) or not models or any(not isinstance(m, str) for m in models):
        raise ValueError("Choose one or more distribution models.")
    confidence = settings.get("confidence", 0.95)
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise ValueError("Confidence must be a number between zero and one.")
    unit = settings.get("unit", "Hours")
    if unit not in {"Hours", "Minutes", "Seconds", "Days", "Months", "Years", "Cycles", "Fraction"}:
        raise ValueError("Choose a supported exposure unit.")
    evidence = request.get("engineering_evidence", {"origin": "Unspecified"})
    if not isinstance(evidence, dict) or evidence.get("origin") not in ORIGINS:
        raise ValueError("Choose a supported evidence origin.")
    if any(
        not isinstance(evidence.get(k, ""), str) or len(evidence.get(k, "")) > 2000
        for k in EVIDENCE_FIELDS
    ):
        raise ValueError("Keep each evidence description within 2,000 characters.")
    evidence = {"origin": evidence["origin"], **{k: evidence.get(k, "") for k in EVIDENCE_FIELDS}}
    data = validate_data(rows_frame(rows))
    settings = {"models": models, "confidence": confidence, "unit": unit}
    result = fit_models(data, models, confidence=confidence)
    observations = json.loads(data.to_json(orient="records"))

    def encode(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

    inputs = {"rows": observations, "settings": settings}
    run = {
        "id": uuid4().hex,
        "created_at": datetime.now(UTC).isoformat(),
        "analysis_id": request["analysis_id"],
        "analysis_name": "Life Data",
        "project_id": request["project_id"],
        "workspace": "life",
        "dataset_id": request["dataset_id"],
        "dataset_name": "Life observations",
        "owner": owner,
        "data": observations,
        "data_hash": hashlib.sha256(encode(observations).encode()).hexdigest(),
        "settings": {**settings, "unit": unit.lower(), "confidence": confidence * 100},
        "view": {},
        "notes": "",
        "engineering_evidence": evidence,
        "input_revision": revision,
        "input_sha256": hashlib.sha256(encode(inputs).encode()).hexdigest(),
        "result": pack(result),
    }
    from integration_allocation import attach

    return {"schema": 1, "request_id": request["request_id"], "run": attach(run, request)}


def calculate_full_life(request) -> dict[str, Any]:
    from analysis import validate_data
    from integration_life import evaluate
    from life_data import rows_frame
    from projects import DEFAULT_SETTINGS, DEFAULT_VIEW, fingerprint, frame_rows

    settings, result, assumptions, plot = evaluate(request)
    data = frame_rows(validate_data(rows_frame(settings.pop("rows"))))
    evidence = settings.pop("engineering_evidence")
    encoded = json.dumps({"rows": data, "settings": settings}, sort_keys=True, allow_nan=False)
    run = {
        "id": uuid4().hex,
        "created_at": datetime.now(UTC).isoformat(),
        "analysis_id": request["analysis_id"],
        "analysis_name": request.get("name") or "Life Data",
        "project_id": request["project_id"],
        "workspace": "life",
        "dataset_id": request["dataset_id"],
        "dataset_name": "Life observations",
        "owner": request["owner"],
        "data": data,
        "data_hash": hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(),
        "settings": {key: settings[key] for key in DEFAULT_SETTINGS},
        "view": {k: settings.get(k, v) for k, v in DEFAULT_VIEW.items()},
        "notes": "",
        "engineering_evidence": evidence,
        "input_revision": request["input_revision"],
        "input_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
        "result": result,
        "assumptions": assumptions,
        "plot": plot,
        "tool_inputs": request["settings"],
        "fingerprint": fingerprint(data, {key: settings[key] for key in DEFAULT_SETTINGS}),
    }
    from integration_allocation import attach

    return {"schema": 1, "request_id": request["request_id"], "run": attach(run, request)}


def catalog(root):
    """Read existing SQLite projects with read-only connections, preserving their IDs."""
    records = []
    for path in sorted(Path(root).glob("*/project.sqlite3")):
        if path.is_symlink() or path.parent.is_symlink():
            continue
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            connection.execute("BEGIN")
            saved = connection.execute(
                "SELECT version,document FROM versions ORDER BY version DESC LIMIT 1"
            ).fetchone()
            if saved is None:
                continue
            document = json.loads(saved[1])
            records.append(
                {
                    "id": document["id"],
                    "name": document["name"],
                    "revision": saved[0],
                    "parts": [
                        {k: p.get(k) for k in ["id", "name", "number", "revision", "description"]}
                        for p in document.get("parts", [])
                    ],
                    "systems": document.get("systems", []),
                    "analyses": [
                        {k: a.get(k) for k in ["id", "name", "workspace", "part_id", "system_id"]}
                        for a in document.get("analyses", [])
                    ],
                    "saved_runs": connection.execute("SELECT count(*) FROM runs").fetchone()[0],
                    "read_only": True,
                }
            )
        finally:
            connection.close()
    return records


def calculate_tool(request) -> dict[str, Any]:
    """Save an immutable snapshot from a native Workstation calculation."""
    from integration_tools import evaluate, snapshot_view, tool_catalog

    if not isinstance(request, dict) or request.get("schema") != 1:
        raise ValueError("Unsupported calculation request format.")
    spec = next((t for t in tool_catalog() if t["id"] == request.get("tool")), None)
    if spec is None:
        raise ValueError("Unsupported Workstation tool.")
    for key in ["request_id", "project_id", "analysis_id"]:
        if not isinstance(request.get(key), str) or not 1 <= len(request[key]) <= 128:
            raise ValueError(f"A valid {key} is required.")
    if type(request.get("input_revision")) is not int or request["input_revision"] < 0:
        raise ValueError("An input revision is required.")
    owner = request.get("owner", {})
    system_only = request["tool"] in {"system", "system_allocation", "system_comparison"}
    if (
        owner.get("kind") not in {"part", "system"}
        or not owner.get("id")
        or (system_only and owner["kind"] != "system")
        or (
            owner["kind"] == "system"
            and any(p["id"] == owner["id"] for p in request.get("parts", []))
        )
    ):
        raise ValueError("Choose the correct Part or System owner.")
    evaluation = {
        **request,
        "dependencies": {
            k: v for k, v in request.get("dependencies", {}).items() if k != "allocation"
        },
    }
    settings, result, assumptions, plot = evaluate(evaluation)
    settings.setdefault("models", [])
    settings.setdefault("confidence", 95)
    encoded = json.dumps(request, sort_keys=True, allow_nan=False)
    run = {
        "id": uuid4().hex,
        "created_at": datetime.now(UTC).isoformat(),
        "analysis_id": request["analysis_id"],
        "analysis_name": request.get("name") or spec["name"],
        "project_id": request["project_id"],
        "workspace": request["tool"],
        "owner": owner,
        "settings": settings,
        "view": snapshot_view(request["tool"], settings),
        "data": settings.get("rows", []),
        "data_hash": hashlib.sha256(
            json.dumps(settings.get("rows", []), sort_keys=True).encode()
        ).hexdigest(),
        "input_revision": request["input_revision"],
        "input_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
        "engineering_evidence": {"origin": "Unspecified"},
        "result": result,
        "assumptions": assumptions,
        "dependencies": request.get("dependencies", {}),
        "tool_inputs": request.get("settings", {}),
        "plot": plot,
    }
    from integration_allocation import attach

    return {"schema": 1, "request_id": request["request_id"], "run": attach(run, request)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--tools", action="store_true")
    parser.add_argument("--life", action="store_true")
    args = parser.parse_args()
    try:
        with redirect_stdout(io.StringIO()):
            if args.life:
                from integration_life import configuration

                response = configuration()
            elif args.tools:
                from integration_tools import tool_catalog

                response = {"tools": tool_catalog()}
            elif args.catalog is not None:
                response = {"projects": catalog(args.catalog)}
            else:
                raw = sys.stdin.buffer.read(32_000_001)
                if len(raw) > 32_000_000:
                    raise ValueError("Request is too large.")
                request = json.loads(raw)
                if not isinstance(request, dict):
                    raise TypeError("Send a JSON object.")
                for key in ("settings", "dependencies"):
                    if request.get(key) is not None and not isinstance(request[key], dict):
                        raise TypeError(f"{key} must be an object.")
                if request.get("action") == "artifact":
                    from integration_artifacts import artifact

                    response = artifact(request)
                elif request.get("action") == "model_catalog":
                    from integration_handoffs import model_catalog

                    response = model_catalog(request["runs"])
                elif request.get("action") == "handoff":
                    from integration_handoffs import create

                    response = create(request)
                elif request.get("action") == "dataset_config":
                    from integration_datasets import configuration

                    response = configuration()
                elif request.get("action") == "dataset_operation":
                    from integration_datasets import operation

                    response = operation(request)
                elif request.get("action") == "saved_plot":
                    from integration_plots import saved_plot

                    response = saved_plot(request["run"])
                elif request.get("action") == "import_archive":
                    from integration_projects import import_archive

                    response = import_archive(request["path"])
                elif request.get("action") == "import_project":
                    from integration_projects import import_project

                    response = import_project(
                        Path(__file__).parent / "projects", request["project_id"]
                    )
                elif request.get("action") == "system_diagram":
                    from integration_systems import diagram

                    response = diagram(request)
                elif request.get("action") == "system_context":
                    from integration_systems import context

                    response = context(request)
                elif request.get("action") == "mechanism_context":
                    from integration_mechanism import context

                    response = context(request)
                elif request.get("action") == "mission_models":
                    from integration_mission import model_options

                    response = model_options(request["runs"])
                elif request.get("action") == "profile_operation":
                    from integration_mission import profile_operation

                    response = profile_operation(request)
                else:
                    response = (
                        calculate_tool(request) if request.get("tool") else calculate_life(request)
                    )
        print(json.dumps(response, allow_nan=False))
    except KeyError as error:
        print(json.dumps({"error": f"The request is missing {error.args[0]}."}))
        raise SystemExit(2) from error
    except (ValueError, TypeError) as error:
        print(json.dumps({"error": str(error)}))
        raise SystemExit(2) from error


if __name__ == "__main__":
    main()
