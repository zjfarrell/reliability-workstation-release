"""Identity, project permissions and audit records for the shared server.

Only claims already verified by Streamlit's OIDC client enter this boundary.
Email addresses and project documents never confer access. The registry lock
serializes permission changes with storage operations, including backup.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import time
import tomllib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from projects import ProjectStore, identifier, now


class AccessDenied(PermissionError):
    """The current identity may not perform this operation."""


def server_mode() -> bool:
    mode = os.environ.get("RELIABILITY_MODE", "local")
    if mode not in {"local", "server"}:
        raise ValueError("RELIABILITY_MODE must be local or server.")
    return mode == "server"


@dataclass(frozen=True)
class IdentityPolicy:
    issuer: str
    admin_subjects: frozenset[str]
    session_seconds: int = 3600

    def __post_init__(self) -> None:
        parsed = urlsplit(self.issuer)
        if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment:
            raise ValueError("Configure an exact HTTPS OIDC issuer.")
        if any(not item.strip() for item in self.admin_subjects):
            raise ValueError("Administrator OIDC subjects cannot be blank.")
        if not 60 <= self.session_seconds <= 28800:
            raise ValueError("Session duration must be between 60 seconds and 8 hours.")

    @classmethod
    def load(cls) -> IdentityPolicy:
        config = os.environ.get("RELIABILITY_SERVER_CONFIG")
        if not config:
            raise ValueError("Set RELIABILITY_SERVER_CONFIG before starting server mode.")
        with Path(config).open("rb") as source:
            settings = tomllib.load(source)
        issuer = settings.get("issuer")
        admins = settings.get("admin_subjects")
        duration = settings.get("session_seconds", 3600)
        if (
            not isinstance(issuer, str)
            or not isinstance(admins, list)
            or not all(isinstance(item, str) for item in admins)
            or type(duration) is not int
        ):
            raise ValueError("Invalid server identity configuration.")
        return cls(issuer, frozenset(admins), duration)


@dataclass(frozen=True)
class Principal:
    issuer: str
    subject: str
    name: str
    email: str
    expires_at: float
    admin: bool = False

    @property
    def key(self) -> str:
        raw = json.dumps([self.issuer, self.subject], separators=(",", ":"))
        return hashlib.sha256(raw.encode()).hexdigest()

    def check_expiry(self) -> None:
        if not math.isfinite(self.expires_at) or self.expires_at <= time.time():
            raise AccessDenied("Your sign-in expired. Sign in again to continue.")


def verified_identity(claims: Mapping[str, object], policy: IdentityPolicy) -> Principal:
    """Apply admission policy after OIDC signature/audience/nonce verification."""
    issuer, subject = claims.get("iss"), claims.get("sub")
    issued, expires = claims.get("iat"), claims.get("exp")
    if issuer != policy.issuer or not isinstance(subject, str) or not subject.strip():
        raise AccessDenied("This account is not from the configured identity provider.")
    if (
        type(issued) not in {int, float}
        or type(expires) not in {int, float}
        or not isinstance(issued, (int, float))
        or not isinstance(expires, (int, float))
        or not math.isfinite(issued)
        or not math.isfinite(expires)
        or issued > time.time() + 60
        or expires <= issued
    ):
        raise AccessDenied("The identity provider did not supply valid session timestamps.")
    name, email = claims.get("name"), claims.get("email")
    actor = Principal(
        policy.issuer,
        subject,
        name if isinstance(name, str) else "Engineer",
        email if isinstance(email, str) else "",
        min(float(expires), float(issued) + policy.session_seconds),
        subject in policy.admin_subjects,
    )
    actor.check_expiry()
    return actor


class AccessRegistry:
    def __init__(self, root: Path):
        if not root.is_absolute() or root.is_symlink():
            raise ValueError("Server storage must be an absolute, non-symlink directory.")
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt" and self.root.stat().st_mode & 0o077:
            raise ValueError(
                "Server storage must be private to its service account (directory mode 0700)."
            )
        self.path = self.root / "access.sqlite3"
        if self.path.is_symlink():
            raise ValueError("The access registry cannot be a symlink.")
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL)")
            versions = db.execute("SELECT version FROM schema_version").fetchall()
            if versions and versions != [(1,)]:
                raise ValueError(
                    "Unsupported access-registry schema; restore or upgrade explicitly."
                )
            if not versions:
                db.execute("INSERT INTO schema_version VALUES(1)")
            for statement in (
                "CREATE TABLE IF NOT EXISTS users(identity TEXT PRIMARY KEY, issuer TEXT NOT NULL, "
                "subject TEXT NOT NULL, name TEXT NOT NULL, email TEXT NOT NULL, active INTEGER NOT NULL)",
                "CREATE TABLE IF NOT EXISTS projects(project TEXT PRIMARY KEY, created_at TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS members(project TEXT NOT NULL REFERENCES projects(project), "
                "identity TEXT NOT NULL REFERENCES users(identity), role TEXT NOT NULL "
                "CHECK(role IN ('owner','editor')), PRIMARY KEY(project,identity))",
                "CREATE TABLE IF NOT EXISTS audit(sequence INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL, "
                "actor TEXT NOT NULL, action TEXT NOT NULL, project TEXT, detail TEXT NOT NULL)",
            ):
                db.execute(statement)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def event(
        db: sqlite3.Connection, actor: str, action: str, project: str | None, detail: str = ""
    ) -> None:
        db.execute(
            "INSERT INTO audit(occurred_at,actor,action,project,detail) VALUES(?,?,?,?,?)",
            (now(), actor, action, project, detail),
        )

    def register(self, actor: Principal) -> bool:
        actor.check_expiry()
        with self.transaction() as db:
            previous = db.execute(
                "SELECT active FROM users WHERE identity=?", (actor.key,)
            ).fetchone()
            db.execute(
                "INSERT INTO users VALUES(?,?,?,?,?,?) ON CONFLICT(identity) DO UPDATE SET "
                "name=excluded.name,email=excluded.email",
                (actor.key, actor.issuer, actor.subject, actor.name, actor.email, int(actor.admin)),
            )
            if actor.admin:
                db.execute("UPDATE users SET active=1 WHERE identity=?", (actor.key,))
            if previous is None:
                self.event(db, actor.key, "identity.registered", None)
            return actor.admin or bool(previous and previous[0])

    @staticmethod
    def require_user(db: sqlite3.Connection, actor: Principal, *, admin: bool = False) -> None:
        actor.check_expiry()
        row = db.execute("SELECT active FROM users WHERE identity=?", (actor.key,)).fetchone()
        if not row or not row[0] or (admin and not actor.admin):
            raise AccessDenied("Your account does not have access to this operation.")

    def project_path(self, path: Path) -> Path:
        if (
            path.is_symlink()
            or path.resolve().parent != self.root
            or (path / "project.sqlite3").is_symlink()
            or not path.name
        ):
            raise AccessDenied("Project location is outside the server storage boundary.")
        return path.resolve()

    def require_project(
        self, db: sqlite3.Connection, actor: Principal, project: str, *, owner: bool = False
    ) -> None:
        self.require_user(db, actor)
        if not db.execute("SELECT 1 FROM projects WHERE project=?", (project,)).fetchone():
            raise AccessDenied("This project has not been assigned for server access.")
        row = db.execute(
            "SELECT role FROM members WHERE project=? AND identity=?", (project, actor.key)
        ).fetchone()
        if not actor.admin and (not row or (owner and row[0] != "owner")):
            raise AccessDenied("You no longer have access to this project.")

    def authorize(self, actor: Principal, path: Path) -> None:
        path = self.project_path(path)
        with self.transaction() as db:
            self.require_project(db, actor, path.name)

    def existing_store(self, path: Path, actor: str = "local") -> ProjectStore:
        path = self.project_path(path)
        if not (path / "project.sqlite3").is_file():
            raise FileNotFoundError(
                "The assigned project database is missing. Restore it from backup."
            )
        return ProjectStore(path, actor=actor)

    def users(self, actor: Principal) -> list[tuple[str, str, str, bool]]:
        with self.transaction() as db:
            self.require_user(db, actor)
            rows = db.execute(
                "SELECT identity,name,email,active FROM users ORDER BY name"
            ).fetchall()
            return [(str(a), str(b), str(c), bool(d)) for a, b, c, d in rows]

    def approve(self, actor: Principal, identity: str, active: bool) -> None:
        with self.transaction() as db:
            self.require_user(db, actor, admin=True)
            if identity == actor.key:
                raise ValueError("You cannot disable your own administrator account.")
            if not db.execute("SELECT 1 FROM users WHERE identity=?", (identity,)).fetchone():
                raise ValueError("The account must sign in once before approval.")
            db.execute("UPDATE users SET active=? WHERE identity=?", (int(active), identity))
            self.event(
                db, actor.key, "account.enabled" if active else "account.disabled", None, identity
            )

    def members(self, actor: Principal, path: Path) -> list[tuple[str, str]]:
        path = self.project_path(path)
        with self.transaction() as db:
            self.require_project(db, actor, path.name, owner=True)
            return db.execute(
                "SELECT identity,role FROM members WHERE project=?", (path.name,)
            ).fetchall()

    def set_member(self, actor: Principal, path: Path, identity: str, role: str | None) -> None:
        if role not in {None, "owner", "editor"}:
            raise ValueError("Choose Owner, Editor, or Remove access.")
        path = self.project_path(path)
        with self.transaction() as db:
            self.require_project(db, actor, path.name, owner=True)
            if not db.execute(
                "SELECT 1 FROM users WHERE identity=? AND active=1", (identity,)
            ).fetchone():
                raise ValueError("Choose an approved account.")
            owners = db.execute(
                "SELECT identity FROM members WHERE project=? AND role='owner'", (path.name,)
            ).fetchall()
            if owners == [(identity,)] and role != "owner":
                raise ValueError("A project must retain at least one owner.")
            if role is None:
                db.execute(
                    "DELETE FROM members WHERE project=? AND identity=?", (path.name, identity)
                )
            else:
                db.execute(
                    "INSERT INTO members VALUES(?,?,?) ON CONFLICT(project,identity) DO UPDATE SET role=excluded.role",
                    (path.name, identity, role),
                )
            self.event(
                db, actor.key, "project.access_changed", path.name, json.dumps([identity, role])
            )

    def claim(self, actor: Principal, path: Path) -> None:
        """Explicit administrator adoption; an uploaded document cannot claim a path."""
        path = self.project_path(path)
        with self.transaction() as db:
            self.require_user(db, actor, admin=True)
            if db.execute("SELECT 1 FROM projects WHERE project=?", (path.name,)).fetchone():
                raise ValueError("This project is already assigned.")
            if not (path / "project.sqlite3").is_file():
                raise ValueError("Choose an existing project database.")
            ProjectStore(path).load()
            self._assign(db, actor, path)
            self.event(db, actor.key, "project.adopted", path.name)

    def _assign(self, db: sqlite3.Connection, actor: Principal, path: Path) -> None:
        db.execute("INSERT INTO projects VALUES(?,?)", (path.name, now()))
        db.execute("INSERT INTO members VALUES(?,?,'owner')", (path.name, actor.key))

    def create(self, actor: Principal, document) -> Path:
        with self.transaction() as db:
            self.require_user(db, actor)
            path = self.root / identifier()
            ProjectStore(path, actor=actor.key).save(document, 0)
            self._assign(db, actor, path)
            self.event(db, actor.key, "project.created", path.name)
            return path

    def import_archive(self, actor: Principal, content: bytes) -> Path:
        from projects import import_project_archive

        with self.transaction() as db:
            self.require_user(db, actor)
            path = import_project_archive(content, root=self.root)
            self._assign(db, actor, path)
            self.event(db, actor.key, "project.imported", path.name)
            return path

    def list_projects(self, actor: Principal):
        with self.transaction() as db:
            self.require_user(db, actor)
            rows = db.execute(
                "SELECT project FROM projects ORDER BY project"
                if actor.admin
                else "SELECT project FROM members WHERE identity=? ORDER BY project",
                () if actor.admin else (actor.key,),
            ).fetchall()
            projects, errors = [], []
            for (project,) in rows:
                try:
                    path = self.project_path(self.root / project)
                    doc, _, saved = self.existing_store(path).load()
                    projects.append({"path": str(path), "name": doc["name"], "saved": saved})
                except (sqlite3.Error, ValueError, KeyError, TypeError, OSError):
                    errors.append(
                        "An assigned project could not be read. Contact the administrator."
                    )
            return sorted(projects, key=lambda item: item["saved"], reverse=True), errors

    @contextmanager
    def operation(self, actor: Principal, path: Path, action: str) -> Iterator[ProjectStore]:
        path = self.project_path(path)
        with self.transaction() as db:
            self.require_project(db, actor, path.name)
            # Mutations also write their audit record inside the project commit.
            # The central registry records reads, exports and access administration.
            self.event(db, actor.key, action, path.name)
            yield self.existing_store(path, actor.key)


class AuthorizedProjectStore:
    """The server UI uses only this checked storage interface."""

    def __init__(self, registry: AccessRegistry, actor: Principal, directory: Path):
        self.registry, self.actor = registry, actor
        self.directory = registry.project_path(directory)
        registry.authorize(actor, self.directory)

    def load(self, version=None):
        with self.registry.operation(self.actor, self.directory, "project.read") as store:
            return store.load(version)

    def save(self, document, expected_version, run=None):
        with self.registry.operation(self.actor, self.directory, "project.save") as store:
            return store.save(document, expected_version, run)

    def history(self):
        with self.registry.operation(self.actor, self.directory, "project.history") as store:
            return store.history()

    def runs(self):
        with self.registry.operation(self.actor, self.directory, "run.list") as store:
            return store.runs()

    def get_run(self, run_id):
        with self.registry.operation(self.actor, self.directory, "run.read") as store:
            return store.get_run(run_id)

    def save_report(self, title, run_ids, html, pdf):
        with self.registry.operation(self.actor, self.directory, "report.save") as store:
            return store.save_report(title, run_ids, html, pdf)

    def reports(self):
        with self.registry.operation(self.actor, self.directory, "report.list") as store:
            return store.reports()

    def get_report(self, report_id):
        with self.registry.operation(self.actor, self.directory, "report.read") as store:
            return store.get_report(report_id)

    def export(self):
        with self.registry.operation(self.actor, self.directory, "project.export") as store:
            return store.export()
