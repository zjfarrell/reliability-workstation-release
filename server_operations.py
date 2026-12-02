"""Consistent server backups and verified restore into a new directory only.

Run `python -m server_operations --help`. Credentials live outside this backup.
The service must use AuthorizedProjectStore so its writes share the registry lock.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath

from projects import now
from server_access import AccessRegistry


def read_database(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def verify_database(path: Path, *, registry: bool = False) -> dict[str, int]:
    """Verify both SQLite structure and references used by historical results."""
    with closing(read_database(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError(f"Database integrity check failed: {path.name}")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')").fetchone():
            raise ValueError("Unexpected executable schema in a project database.")
        if registry:
            if db.execute("SELECT version FROM schema_version").fetchall() != [(1,)]:
                raise ValueError("Unsupported access-registry schema.")
            if db.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("The access registry has broken references.")
            if db.execute(
                "SELECT project FROM projects WHERE NOT EXISTS (SELECT 1 FROM members "
                "WHERE members.project=projects.project AND role='owner')"
            ).fetchone():
                raise ValueError("A registered project has no owner.")
            return {"projects": db.execute("SELECT COUNT(*) FROM projects").fetchone()[0]}
        datasets: set[str] = set()
        for revision, raw in db.execute("SELECT revision,rows_json FROM datasets"):
            if hashlib.sha256(raw.encode()).hexdigest() != revision or not isinstance(
                json.loads(raw), list
            ):
                raise ValueError("Dataset content does not match its saved revision.")
            datasets.add(revision)
        for (raw,) in db.execute("SELECT document FROM versions"):
            document = json.loads(raw)
            if document.get("schema") != 1:
                raise ValueError("Unsupported project document schema.")
            for data in document["datasets"]:
                if data["revision"] not in datasets:
                    raise ValueError("A saved version references missing dataset content.")
        runs: set[str] = set()
        for run_id, raw in db.execute("SELECT id,snapshot FROM runs"):
            if json.loads(raw).get("id") != run_id:
                raise ValueError("Saved result identity does not match its record.")
            runs.add(run_id)
        for (raw,) in db.execute("SELECT run_ids FROM reports"):
            if not set(json.loads(raw)).issubset(runs):
                raise ValueError("A report references a missing saved result.")
        return {
            "versions": db.execute("SELECT COUNT(*) FROM versions").fetchone()[0],
            "runs": len(runs),
            "reports": db.execute("SELECT COUNT(*) FROM reports").fetchone()[0],
        }


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def snapshot_database(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(read_database(source)) as incoming, closing(sqlite3.connect(target)) as outgoing:
        incoming.backup(outgoing)


def verify_snapshot(directory: Path) -> dict[str, dict[str, int]]:
    results = {"access.sqlite3": verify_database(directory / "access.sqlite3", registry=True)}
    with closing(read_database(directory / "access.sqlite3")) as db:
        registered = {row[0] for row in db.execute("SELECT project FROM projects")}
    found: set[str] = set()
    for path in directory.glob("*/project.sqlite3"):
        found.add(path.parent.name)
        results[path.relative_to(directory).as_posix()] = verify_database(path)
    if not registered.issubset(found):
        raise ValueError("The backup is missing a registered project database.")
    return results


def backup(root: Path, destination: Path) -> dict[str, dict[str, int]]:
    if destination.exists():
        raise FileExistsError(
            "Choose a new backup filename; existing backups are never overwritten."
        )
    if not (root / "access.sqlite3").is_file():
        raise ValueError("Choose an initialized server storage directory.")
    access = AccessRegistry(root)
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        staged = Path(temporary) / "snapshot"
        staged.mkdir(mode=0o700)
        with access.transaction() as db:
            paths = [access.path]
            for path in sorted(access.root.glob("*/project.sqlite3")):
                access.project_path(path.parent)
                paths.append(path)
            for path in paths:
                snapshot_database(path, staged / path.relative_to(access.root))
            verified = verify_snapshot(staged)
            files = {name: digest(staged / name) for name in verified}
            manifest = {"format": 1, "created_at": now(), "sha256": files, "verified": verified}
            archive_path = Path(temporary) / "backup.zip"
            with archive_path.open("xb") as output:
                os.fchmod(output.fileno(), 0o600)
                with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                    for name in files:
                        archive.write(staged / name, name)
                    archive.writestr("manifest.json", json.dumps(manifest, indent=2))
                output.flush()
                os.fsync(output.fileno())
            # A hard link publishes the complete file without replacing anything.
            os.link(archive_path, destination)
            access.event(db, "maintenance", "server.backup", None, destination.name)
    return verified


def restore(archive_path: Path, destination: Path, *, max_bytes: int = 10 * 1024**3):
    if destination.exists():
        raise FileExistsError("Restore requires a new directory; it never overwrites live storage.")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        staged = Path(temporary) / "restored"
        staged.mkdir(mode=0o700)
        with zipfile.ZipFile(archive_path) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if len(names) != len(set(names)) or len(names) > 10001:
                raise ValueError("Duplicate or excessive backup entries.")
            if sum(entry.file_size for entry in entries) > max_bytes:
                raise ValueError("Backup exceeds the configured restore size limit.")
            if archive.getinfo("manifest.json").file_size > 1024 * 1024:
                raise ValueError("Backup manifest is too large.")
            manifest = json.loads(archive.read("manifest.json"))
            files = manifest.get("sha256")
            if (
                manifest.get("format") != 1
                or not isinstance(files, dict)
                or "access.sqlite3" not in files
            ):
                raise ValueError("Unsupported server backup format.")
            if set(names) != {*files, "manifest.json"}:
                raise ValueError("Backup contents do not match the manifest.")
            for name, expected in files.items():
                parts = PurePosixPath(name).parts
                if name != "access.sqlite3" and (
                    len(parts) != 2
                    or parts[0] in {".", "..", "/"}
                    or parts[1] != "project.sqlite3"
                    or "\\" in name
                ):
                    raise ValueError("Unexpected path in server backup.")
                target = staged / name
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.open(name) as source, target.open("xb") as output:
                    os.fchmod(output.fileno(), 0o600)
                    while chunk := source.read(1024 * 1024):
                        output.write(chunk)
                    output.flush()
                    os.fsync(output.fileno())
                if digest(target) != expected:
                    raise ValueError("Backup checksum verification failed.")
        verified = verify_snapshot(staged)
        # Reserve the destination exclusively, then replace only our empty directory.
        destination.mkdir(mode=0o700)
        try:
            os.replace(staged, destination)
        except BaseException:
            destination.rmdir()
            raise
    return verified


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    save = commands.add_parser("backup", help="Back up every project and its access registry")
    save.add_argument("--root", type=Path, required=True)
    save.add_argument("--destination", type=Path, required=True)
    recover = commands.add_parser("restore", help="Verify and restore into a new directory")
    recover.add_argument("archive", type=Path)
    recover.add_argument("--destination", type=Path, required=True)
    identities = commands.add_parser(
        "identities", help="Operator-only list of verified identities for administrator bootstrap"
    )
    identities.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "identities":
        with closing(read_database(args.root / "access.sqlite3")) as db:
            print(
                json.dumps(
                    [
                        dict(
                            zip(
                                ["identity", "issuer", "subject", "name", "email", "active"],
                                row,
                                strict=True,
                            )
                        )
                        for row in db.execute(
                            "SELECT identity,issuer,subject,name,email,active FROM users"
                        )
                    ],
                    indent=2,
                )
            )
        return
    result = (
        backup(args.root, args.destination)
        if args.command == "backup"
        else restore(args.archive, args.destination)
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
