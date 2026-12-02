"""Descriptive records kept outside numerical inputs and immutable after saving."""

import hashlib
import platform
import shutil
import subprocess
import tomllib
from copy import deepcopy
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ORIGINS = ["Unspecified", "Supplier", "Test", "Field", "Synthetic", "Assumed"]
EVIDENCE_FIELDS = {
    "reference": "Source / reference and revision",
    "population": "Represented population",
    "failure_criterion": "Functional failure criterion",
    "stopping": "Censoring / stopping description",
    "conditions": "Applicable conditions and limits",
}
DESCRIPTIVE_KEYS = {
    "engineering_evidence",
    "build_provenance",
    "evidence_recorded_at",
    "evidence_parent_run_id",
}


def evidence(record):
    value = record.get("engineering_evidence", {})
    return {
        "origin": value.get("origin", "Unspecified"),
        **{k: value.get(k, "") for k in EVIDENCE_FIELDS},
    }


def evidence_record(record):
    return {
        "engineering_evidence": evidence(record),
        "evidence_recorded_at": record.get(
            "evidence_recorded_at", record.get("created_at", "Unspecified")
        ),
        "evidence_parent_run_id": record.get("evidence_parent_run_id"),
    }


def save_evidence(doc, dataset_id, values):
    if values.get("origin") not in ORIGINS:
        raise ValueError("Choose a supported evidence origin.")
    if any(
        not isinstance(values.get(k, ""), str) or len(values.get(k, "")) > 2000
        for k in EVIDENCE_FIELDS
    ):
        raise ValueError("Keep each evidence description within 2,000 characters.")
    out = deepcopy(doc)
    dataset = next(d for d in out["datasets"] if d["id"] == dataset_id)
    dataset["engineering_evidence"] = {
        "origin": values["origin"],
        **{k: values.get(k, "").strip() for k in EVIDENCE_FIELDS},
    }
    return out


def calculation_inputs(value):
    """Ignore only the new descriptive fields, including inside pinned sources."""
    if isinstance(value, dict):
        return {k: calculation_inputs(v) for k, v in value.items() if k not in DESCRIPTIVE_KEYS}
    if isinstance(value, list):
        return [calculation_inputs(v) for v in value]
    return value


def attach_evidence(doc, dataset_id, analysis_id, kind, run):
    """Create a new annotation of unchanged results, only for unchanged inputs."""
    from data_assets import analysis_fingerprint, consumers
    from projects import identifier, now

    out = deepcopy(doc)
    dataset = next(d for d in out["datasets"] if d["id"] == dataset_id)
    mode = next(
        mode
        for a, workspace, mode in consumers(out, dataset_id)
        if a["id"] == analysis_id and workspace == kind
    )
    if (
        mode.get("last_run_id") != run["id"]
        or analysis_fingerprint(dataset, mode["settings"]) != run["fingerprint"]
    ):
        raise ValueError(
            "Calculation inputs changed. Run the analysis before attaching current evidence."
        )
    saved = deepcopy(run)
    recorded_at = now()
    saved.update(
        id=identifier(),
        created_at=recorded_at,
        evidence_recorded_at=recorded_at,
        engineering_evidence=evidence(dataset),
        evidence_parent_run_id=run["id"],
    )
    mode["last_run_id"] = saved["id"]
    return out, saved


def build_provenance(root=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parent
    project = root / "pyproject.toml"
    app_version = (
        tomllib.loads(project.read_text())["project"]["version"]
        if project.exists()
        else "Unspecified"
    )
    digest = hashlib.sha256()
    paths = sorted(
        [
            *root.glob("*.py"),
            *root.glob("reliability_core/**/*.py"),
            *root.glob("pyproject.toml"),
            *root.glob("uv.lock"),
        ]
    )
    for path in paths:
        digest.update(
            path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes() + b"\0"
        )
    revision, dirty = "Unspecified", None
    git = shutil.which("git")
    if git and (root / ".git").exists():
        try:
            revision = subprocess.run(  # noqa: S603 - fixed read-only git arguments, no shell
                [git, "rev-parse", "HEAD"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout.strip()
            dirty = bool(
                subprocess.run(  # noqa: S603 - fixed read-only git arguments, no shell
                    [git, "status", "--porcelain"],
                    cwd=root,
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout.strip()
            )
        except (OSError, subprocess.SubprocessError):
            revision, dirty = "Unspecified", None
    packages = {}
    for name in ("reliability", "numpy", "scipy", "pandas", "autograd"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = "Unspecified"
    return {
        "status": "Recorded at first result serialization",
        "recorded_at": datetime.now(UTC).isoformat(),
        "application_version": app_version,
        "revision": revision,
        "working_tree_changed": dirty,
        "source_sha256": digest.hexdigest() if paths else "Unspecified",
        "lock_sha256": hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest()
        if (root / "uv.lock").exists()
        else "Unspecified",
        "python": platform.python_version(),
        "packages": packages,
    }


def provenance(result):
    """Memoize on the result, not the process; restored old results stay unknown."""
    if not hasattr(result, "build_provenance"):
        result.build_provenance = build_provenance()
    return deepcopy(result.build_provenance)


def record_tables(run):
    """Saved values only; downstream reports also show embedded source records."""
    records = [("Result", run)]
    seen = set()

    def visit(value):
        if isinstance(value, dict):
            if "run_id" in value and "model" in value:
                key = value["run_id"]
                if key not in seen:
                    seen.add(key)
                    records.append(
                        (
                            "Source " + str(value.get("analysis_name", key)),
                            value.get("reference", value),
                        )
                    )
            for nested in value.values():
                visit(nested)
        elif isinstance(value, list):
            for nested in value:
                visit(nested)

    visit(run.get("settings", {}))
    for label, record in records:
        build = record.get(
            "build_provenance",
            record.get("result", {}).get("build_provenance", {"status": "Unspecified"}),
        )
        rows = [("Status", build.get("status", "Unspecified"))]
        rows += [
            (k.replace("_", " ").title(), str(v))
            for k, v in build.items()
            if k != "status" and k != "packages"
        ]
        rows += [(name, v) for name, v in build.get("packages", {}).items()]
        yield label + " · software record", rows
        if label != "Result" or run.get("workspace", "life") in {"life", "alt", "alt_dual"}:
            item = evidence(record)
            yield (
                label + " · engineering evidence",
                [
                    ("Origin", item["origin"]),
                    (
                        "Evidence recorded",
                        record.get(
                            "evidence_recorded_at",
                            record.get("created_at", record.get("saved_at", "Unspecified")),
                        ),
                    ),
                    (
                        "Earlier result (annotation only)",
                        record.get("evidence_parent_run_id") or "—",
                    ),
                    *[(title, item[k] or "Unspecified") for k, title in EVIDENCE_FIELDS.items()],
                ],
            )
