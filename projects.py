"""Portable local projects: transactional autosaves and immutable result snapshots."""

import hashlib
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from estimates import ESTIMATE_DEFAULTS
from fitting import FIT_DEFAULTS
from life_diagnostics import DEFAULTS as DIAGNOSTIC_DEFAULTS
from reliability_core.identity import identifier as identifier

DEFAULT_SETTINGS = {
    "unit": "hours",
    "models": ["Weibull", "Lognormal", "Exponential", "Gamma"],
    "confidence": 95,
    **FIT_DEFAULTS,
    **ESTIMATE_DEFAULTS,
}
# View fields include saved diagnostics payloads as well as scalar controls.
DEFAULT_VIEW: dict[str, object] = {
    "selected": "Weibull",
    "mission": 1000.0,
    "plot_view": "Survival",
    "show_points": True,
    "show_fitted_ci": True,
    "show_all": False,
    "show_km": False,
    "show_km_ci": False,
    "diagnostic_reference": "Observed data",
}
DEFAULT_VIEW["show_components"] = False
DEFAULT_VIEW["ci_orientation"] = "Reliability"

DEFAULT_VIEW.update(DIAGNOSTIC_DEFAULTS)


def now():
    return datetime.now(UTC).isoformat()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def frame_rows(frame):
    # Preserve incomplete edits as nulls; analysis validation happens separately.
    return json.loads(frame.to_json(orient="records"))


def fingerprint(rows, settings):
    from result_records import DESCRIPTIVE_KEYS, calculation_inputs

    settings = {k: calculation_inputs(v) for k, v in settings.items() if k not in DESCRIPTIVE_KEYS}
    # Adding an optional mission handoff must not invalidate existing plans.
    settings = {k: v for k, v in settings.items() if k != "mission_profile_source" or v is not None}
    if settings.get("mode") != "Sequential testing":
        settings = {k: v for k, v in settings.items() if not k.startswith("seq_")}
    if settings.get("mode") != "MTBF / MTTF":
        settings = {k: v for k, v in settings.items() if not k.startswith("mean_")}
    if settings.get("mode") != "Plan test duration":
        settings = {k: v for k, v in settings.items() if not k.startswith("duration_")}
    # New default options are equivalent to the original MLE behavior.
    defaults = {**FIT_DEFAULTS, **ESTIMATE_DEFAULTS}
    settings = {k: v for k, v in settings.items() if k not in defaults or v != defaults[k]}
    # Presentation metadata does not change a fit; keep older ALT runs reusable.
    settings = {
        k: v
        for k, v in settings.items()
        if k not in {"stress_type", "stress_type2", "stress_custom_unit", "stress_custom_unit2"}
    }
    if (
        isinstance(settings.get("confidence"), (int, float))
        and float(settings["confidence"]).is_integer()
    ):
        settings["confidence"] = int(settings["confidence"])
    rows = [
        {
            **row,
            "Time": float(row["Time"])
            if isinstance(row.get("Time"), (int, float))
            else row.get("Time"),
        }
        for row in rows
    ]
    # Count=1 and a missing Count mean the same input. Preserve pre-count
    # fingerprints so existing completed analyses reopen without a refit.
    for row in rows:
        if row.get("Count") == 1:
            row.pop("Count")
        elif isinstance(row.get("Count"), (int, float)):
            row["Count"] = float(row["Count"])
    return hashlib.sha256(encode({"rows": rows, "settings": settings}).encode()).hexdigest()


def new_analysis(dataset_id, name="Life analysis", workspace="life"):
    if workspace == "system":
        from system_reliability import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "mission":
        from mission_workspace import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "physics_mechanism":
        from mechanism_models import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "physics_crack":
        from crack_growth import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "physics_strain":
        from strain_life import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "physics":
        from fatigue import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "stress_strength":
        from stress_strength import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "explorer":
        from explorer import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "maintenance":
        from maintenance import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "repairable":
        from repairable import SETTINGS, VIEW

        settings, view = SETTINGS, VIEW
    elif workspace == "planning":
        from planning import PLAN_SETTINGS, PLAN_VIEW

        settings, view = PLAN_SETTINGS, PLAN_VIEW
    elif workspace == "alt_dual":
        from alt import DUAL_SETTINGS, DUAL_VIEW

        settings, view = DUAL_SETTINGS, DUAL_VIEW
    elif workspace == "alt":
        from alt import ALT_SETTINGS, ALT_VIEW

        settings, view = ALT_SETTINGS, ALT_VIEW
    else:
        settings, view = DEFAULT_SETTINGS, DEFAULT_VIEW
    return {
        "id": identifier(),
        "name": name,
        "dataset_id": dataset_id,
        "workspace": workspace,
        "settings": deepcopy(settings),
        "view": deepcopy(view),
        "notes": "",
        "last_run_id": None,
    }


def workspace_group(kind):
    """Legacy ALT kind identifiers share one workspace in the interface."""
    return (
        "alt"
        if kind in {"alt", "alt_dual"}
        else "physics"
        if kind in {"physics", "physics_strain", "physics_crack", "physics_mechanism"}
        else "repairable"
        if kind == "maintenance"
        else kind
    )


def change_repairable_mode(doc, analysis, kind):
    """Keep histories and maintenance specifications as independent saved drafts."""
    previous = analysis.get("workspace", "life")
    if previous not in {"repairable", "maintenance"} or kind not in {"repairable", "maintenance"}:
        raise ValueError("Analysis type applies only to Repairable systems.")
    if kind == previous:
        return
    fields = ("dataset_id", "settings", "view", "last_run_id")
    modes = analysis.setdefault("repairable_modes", {})
    modes[previous] = {k: deepcopy(analysis[k]) for k in fields}
    if kind not in modes:
        source = identifier()
        doc["datasets"].append(
            {
                "id": source,
                "name": "Maintenance specification"
                if kind == "maintenance"
                else "System histories",
                "rows": [],
                "workspace": kind,
            }
        )
        defaults = new_analysis(source, analysis["name"], kind)
        modes[kind] = {k: deepcopy(defaults[k]) for k in fields}
    analysis.update(deepcopy(modes[kind]), workspace=kind)


def change_physics_mode(doc, analysis, kind):
    """Separate fatigue method drafts under one visible workspace."""
    previous = analysis.get("workspace", "life")
    if previous not in {
        "physics",
        "physics_strain",
        "physics_crack",
        "physics_mechanism",
    } or kind not in {"physics", "physics_strain", "physics_crack", "physics_mechanism"}:
        raise ValueError("Analysis type applies only to Physics of Failure.")
    if previous == kind:
        return
    fields = ("dataset_id", "settings", "view", "last_run_id")
    modes = analysis.setdefault("physics_modes", {})
    modes[previous] = {key: deepcopy(analysis[key]) for key in fields}
    if kind not in modes:
        source = identifier()
        doc["datasets"].append(
            {
                "id": source,
                "name": "Mechanism specification"
                if kind == "physics_mechanism"
                else "Crack-growth specification"
                if kind == "physics_crack"
                else "Strain-life specification"
                if kind == "physics_strain"
                else "S-N specification",
                "rows": [],
                "workspace": kind,
            }
        )
        defaults = new_analysis(source, analysis["name"], kind)
        modes[kind] = {key: deepcopy(defaults[key]) for key in fields}
    analysis.update(deepcopy(modes[kind]), workspace=kind)


def change_alt_mode(doc, analysis, kind):
    """Keep each stress count's inputs and results when changing an analysis."""
    previous = analysis.get("workspace", "life")
    if previous not in {"alt", "alt_dual"} or kind not in {"alt", "alt_dual"}:
        raise ValueError("Stress count applies only to ALT analyses.")
    if previous == kind:
        return
    fields = ("dataset_id", "settings", "view", "last_run_id")
    modes = analysis.setdefault("alt_modes", {})
    modes[previous] = {key: deepcopy(analysis[key]) for key in fields}
    if kind not in modes:
        source = next(d for d in doc["datasets"] if d["id"] == analysis["dataset_id"])
        target = deepcopy(source)
        target.update(id=identifier(), workspace=kind)
        # Separate drafts prevent a mode change or example import from changing
        # another analysis that uses the original dataset.
        for row in target["rows"]:
            if kind == "alt_dual":
                row.setdefault("Stress2", None)
            else:
                row.pop("Stress2", None)
        doc["datasets"].append(target)
        defaults = new_analysis(target["id"], analysis["name"], kind)
        for key in defaults["settings"]:
            if key != "models" and key in analysis["settings"]:
                defaults["settings"][key] = deepcopy(analysis["settings"][key])
        for key in defaults["view"]:
            if key not in {"selected", "plot_view"} and key in analysis["view"]:
                defaults["view"][key] = deepcopy(analysis["view"][key])
        if target.get("metadata"):
            from data_assets import metadata_from_settings

            target["metadata"] = metadata_from_settings(kind, defaults["settings"])
        modes[kind] = {key: defaults[key] for key in fields}
    analysis.update(deepcopy(modes[kind]), workspace=kind)


def change_stress_unit(doc, analysis, kind, unit, second=False):
    """Convert one stress, isolating a shared dataset before changing its units."""
    from stress_units import STRESS_TYPES, convert_stress, infer_type

    suffix = "2" if second else ""
    settings, view = analysis["settings"], analysis["view"]
    old_unit = settings["stress_unit" + suffix]
    old_type = settings.get("stress_type" + suffix, infer_type(old_unit))
    if unit not in STRESS_TYPES.get(kind, []):
        raise ValueError("Choose a supported unit for this stress type.")
    source = next(d for d in doc["datasets"] if d["id"] == analysis["dataset_id"])
    rows = deepcopy(source["rows"])
    column = "Stress2" if second else "Stress"
    changed_type = kind != old_type
    use = view["use_stress" + suffix]
    if changed_type:
        for row in rows:
            row[column] = None
        use = 0.0
    else:
        try:
            for row in rows:
                if row.get(column) is not None:
                    row[column] = float(convert_stress(row[column], old_unit, unit))
            use = float(convert_stress(use, old_unit, unit))
        except (ValueError, TypeError):
            raise ValueError("Correct nonnumeric stress values before changing units.") from None
    shared = any(
        (a["id"] != analysis["id"] and a["dataset_id"] == source["id"])
        or any(
            mode.get("dataset_id") == source["id"]
            for key, mode in a.get("alt_modes", {}).items()
            if a["id"] != analysis["id"] or key != analysis["workspace"]
        )
        for a in doc["analyses"]
    )
    if shared:
        source = {**deepcopy(source), "id": identifier()}
        doc["datasets"].append(source)
        analysis["dataset_id"] = source["id"]
    source["rows"] = rows
    settings["stress_unit" + suffix] = unit
    settings["stress_type" + suffix] = kind
    if changed_type:
        settings["stress_name" + suffix] = "Stress" if kind == "Custom" else kind
        settings["stress_custom_unit" + suffix] = ""
    view["use_stress" + suffix] = use
    return changed_type


def new_project(name, data, workspace="life"):
    dataset = {
        "id": identifier(),
        "name": "Mission specification"
        if workspace == "mission"
        else "Maintenance specification"
        if workspace == "maintenance"
        else "Fatigue specification"
        if workspace_group(workspace) == "physics"
        else "Stress–strength specification"
        if workspace == "stress_strength"
        else "Distribution scenario"
        if workspace == "explorer"
        else "Test specification"
        if workspace == "planning"
        else "Example · recurring failures"
        if workspace == "repairable"
        else "Example · component life test",
        "rows": frame_rows(data),
        "workspace": workspace,
    }
    analysis = new_analysis(
        dataset["id"],
        "Mission analysis"
        if workspace == "mission"
        else "Maintenance plan"
        if workspace == "maintenance"
        else "Fatigue analysis"
        if workspace_group(workspace) == "physics"
        else "Stress–strength analysis"
        if workspace == "stress_strength"
        else "Distribution scenario"
        if workspace == "explorer"
        else "Repairable analysis"
        if workspace == "repairable"
        else "Test plan"
        if workspace == "planning"
        else "Dual-stress ALT analysis"
        if workspace == "alt_dual"
        else "ALT analysis"
        if workspace == "alt"
        else "Life analysis",
        workspace,
    )
    return {
        "schema": 1,
        "id": identifier(),
        "name": name.strip() or "Untitled project",
        "active_analysis": analysis["id"],
        "datasets": [dataset],
        "analyses": [analysis],
    }


class SaveConflict(RuntimeError):
    pass


class ProjectStore:
    def __init__(self, directory, *, actor="local"):
        self.actor = actor
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "project.sqlite3"
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS versions(
                    version INTEGER PRIMARY KEY, saved_at TEXT NOT NULL, document TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS datasets(
                    revision TEXT PRIMARY KEY, rows_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs(
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, snapshot TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reports(
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, title TEXT NOT NULL,
                    run_ids TEXT NOT NULL, html BLOB NOT NULL, pdf BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS audit(
                    sequence INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL,
                    actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA synchronous=FULL")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def load(self, version=None):
        with self.connection() as db:
            row = db.execute(
                "SELECT version,saved_at,document FROM versions ORDER BY version DESC LIMIT 1"
                if version is None
                else "SELECT version,saved_at,document FROM versions WHERE version=?",
                () if version is None else (version,),
            ).fetchone()
            if row is None:
                raise ValueError("Project has no saved version.")
            doc = json.loads(row[2])
            if doc.get("schema") != 1:
                raise ValueError("This project format is not supported by this app version.")
            for dataset in doc["datasets"]:
                dataset["rows"] = json.loads(
                    db.execute(
                        "SELECT rows_json FROM datasets WHERE revision=?",
                        (dataset.pop("revision"),),
                    ).fetchone()[0]
                )
            return doc, row[0], row[1]

    def save(self, document, expected_version, run=None):
        """Append a recoverable version, or commit a completed run and draft together.

        The compare-and-swap version prevents an older browser tab overwriting
        newer edits. Dataset content is deduplicated across working versions.
        """
        doc = deepcopy(document)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT version,saved_at,document FROM versions ORDER BY version DESC LIMIT 1"
            ).fetchone()
            version = current[0] if current else 0
            if version != expected_version:
                raise SaveConflict(
                    "This project changed in another session. Reload the saved project before continuing; your local draft has not overwritten it."
                )
            for dataset in doc["datasets"]:
                raw = encode(dataset.pop("rows"))
                revision = hashlib.sha256(raw.encode()).hexdigest()
                db.execute("INSERT OR IGNORE INTO datasets VALUES (?,?)", (revision, raw))
                dataset["revision"] = revision
            payload = encode(doc)
            if run is not None:
                db.execute(
                    "INSERT INTO runs VALUES (?,?,?)", (run["id"], run["created_at"], encode(run))
                )
            if current and current[2] == payload and run is None:
                return version, current[1]
            timestamp = now()
            db.execute("INSERT INTO versions VALUES (?,?,?)", (version + 1, timestamp, payload))
            db.execute(
                "INSERT INTO audit(occurred_at,actor,action,detail) VALUES(?,?,?,?)",
                (timestamp, self.actor, "run.saved" if run else "project.saved", str(version + 1)),
            )
            return version + 1, timestamp

    def history(self):
        with self.connection() as db:
            return db.execute(
                "SELECT version,saved_at FROM versions ORDER BY version DESC"
            ).fetchall()

    def runs(self):
        with self.connection() as db:
            return [
                json.loads(row[0])
                for row in db.execute("SELECT snapshot FROM runs ORDER BY created_at DESC")
            ]

    def get_run(self, run_id):
        with self.connection() as db:
            row = db.execute("SELECT snapshot FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise ValueError("Saved analysis could not be found.")
        return json.loads(row[0])

    def save_report(self, title, run_ids, html, pdf):
        report_id, timestamp = identifier(), now()
        with self.connection() as db:
            for run_id in run_ids:
                if not db.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone():
                    raise ValueError("A report must reference saved analysis results.")
            db.execute(
                "INSERT INTO reports VALUES (?,?,?,?,?,?)",
                (report_id, timestamp, title, encode(run_ids), html, pdf),
            )
            db.execute(
                "INSERT INTO audit(occurred_at,actor,action,detail) VALUES(?,?,?,?)",
                (timestamp, self.actor, "report.saved", report_id),
            )
        return report_id

    def reports(self):
        with self.connection() as db:
            return db.execute(
                "SELECT id,created_at,title FROM reports ORDER BY created_at DESC"
            ).fetchall()

    def get_report(self, report_id):
        with self.connection() as db:
            return db.execute("SELECT html,pdf FROM reports WHERE id=?", (report_id,)).fetchone()

    def export(self):
        # SQLite backup captures a consistent database, including all reports.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "project.sqlite3"
            with self.connection() as source, closing(sqlite3.connect(target)) as dest:
                source.backup(dest)
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.write(target, "project.sqlite3")
                bundle.writestr(
                    "README.txt",
                    "Reliability Workstation project\nPlace this folder inside the app's projects directory, then refresh the project list. The database contains datasets, autosave history, completed analyses, and generated reports.\n",
                )
            return buffer.getvalue()


def project_root():
    return Path(os.environ.get("RELIABILITY_PROJECTS_DIR", str(Path(__file__).parent / "projects")))


def list_projects():
    root = project_root()
    root.mkdir(parents=True, exist_ok=True)
    projects, errors = [], []
    for path in sorted(root.glob("*/project.sqlite3")):
        try:
            doc, _, saved = ProjectStore(path.parent).load()
            projects.append({"path": str(path.parent), "name": doc["name"], "saved": saved})
        except (sqlite3.Error, ValueError, KeyError, TypeError, OSError) as exc:
            errors.append(f"{path.parent.name}: {exc}")
    return sorted(projects, key=lambda p: p["saved"], reverse=True), errors


def import_project_archive(content, *, root=None):
    """Import only the database entry; never extract arbitrary archive paths."""
    root = project_root() if root is None else Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        entries = [entry for entry in archive.infolist() if entry.filename == "project.sqlite3"]
        if len(entries) != 1 or entries[0].file_size > 100 * 1024 * 1024:
            raise ValueError(
                "Choose a project ZIP containing one project.sqlite3 database (up to 100 MB)."
            )
        raw = archive.read(entries[0])
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp) / "project.sqlite3"
        path.write_bytes(raw)
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("The project database is damaged.")
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')"
            ).fetchone():
                raise ValueError("Project imports cannot contain database triggers or views.")
            # Validate the document before creating any destination project.
            doc = json.loads(
                db.execute(
                    "SELECT document FROM versions ORDER BY version DESC LIMIT 1"
                ).fetchone()[0]
            )
            if (
                doc.get("schema") != 1
                or not isinstance(doc.get("analyses"), list)
                or not isinstance(doc.get("datasets"), list)
            ):
                raise ValueError("Unsupported project format.")
        ProjectStore(tmp).load()
        destination = root / identifier()
        destination.mkdir()
        os.replace(path, destination / "project.sqlite3")
    return destination
