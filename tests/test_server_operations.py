import json
import sqlite3
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from threading import Barrier

import pandas as pd
import pytest
from test_server_access import identity

from organization import empty_project
from projects import ProjectStore, new_project
from server_access import AccessDenied, AccessRegistry, AuthorizedProjectStore
from server_operations import backup, restore, verify_database


@pytest.fixture
def server(tmp_path):
    access = AccessRegistry(tmp_path / "live")
    actor = identity("admin")
    access.register(actor)
    path = access.create(
        actor,
        new_project(
            "Recoverable design",
            pd.DataFrame({"Time": [10.0, 20.0, 30.0], "Status": ["Failed"] * 3}),
        ),
    )
    store = AuthorizedProjectStore(access, actor, path)
    document, revision, _ = store.load()
    document["name"] = "Approved revision"
    store.save(
        document, revision, {"id": "run-1", "created_at": "2026-10-04", "result": {"value": 3.5}}
    )
    report_id = store.save_report(
        "Signed report", ["run-1"], b"<p>Saved result</p>", b"test-pdf-bytes"
    )
    return access, actor, path, report_id


def test_backup_restores_history_results_reports_permissions_and_audits(server, tmp_path):
    access, actor, path, report_id = server
    (access.root / "secrets.toml").write_text("not-for-backup")
    destination = tmp_path / "backups" / "snapshot.zip"
    evidence = backup(access.root, destination)
    assert evidence[f"{path.name}/project.sqlite3"] == {"versions": 2, "runs": 1, "reports": 1}
    with zipfile.ZipFile(destination) as archive:
        assert "secrets.toml" not in archive.namelist()
    assert destination.stat().st_mode & 0o777 == 0o600
    recovered = tmp_path / "recovered"
    assert restore(destination, recovered) == evidence
    recovered_access = AccessRegistry(recovered)
    old = AuthorizedProjectStore(access, actor, path)
    new = AuthorizedProjectStore(recovered_access, actor, recovered / path.name)
    for revision, _ in old.history():
        assert new.load(revision) == old.load(revision)
    assert new.runs() == old.runs()
    assert new.get_report(report_id) == old.get_report(report_id)
    assert recovered_access.members(actor, recovered / path.name) == access.members(actor, path)
    with ProjectStore(recovered / path.name).connection() as db:
        assert db.execute("SELECT actor,action FROM audit ORDER BY sequence").fetchall() == [
            (actor.key, "project.saved"),
            (actor.key, "run.saved"),
            (actor.key, "report.saved"),
        ]
    outsider = identity("outsider")
    recovered_access.register(outsider)
    with pytest.raises(AccessDenied):
        AuthorizedProjectStore(recovered_access, outsider, recovered / path.name)


def test_backup_remains_consistent_during_authorized_writes(server, tmp_path):
    access, actor, path, _ = server
    store = AuthorizedProjectStore(access, actor, path)
    doc, version, _ = store.load()
    barrier = Barrier(2)

    def write():
        current = version
        barrier.wait(timeout=10)
        for index in range(8):
            changed = deepcopy(doc)
            changed["name"] = f"Concurrent {index}"
            current, _ = store.save(changed, current)

    with ThreadPoolExecutor(max_workers=1) as executor:
        writer = executor.submit(write)
        barrier.wait(timeout=10)
        archive = tmp_path / "snapshot.zip"
        backup(access.root, archive)
        writer.result(timeout=30)
    restored = tmp_path / "restored"
    restore(archive, restored)
    document, version, _ = ProjectStore(restored / path.name).load()
    assert store.load(version)[0] == document


def test_existing_backup_and_live_directory_are_never_overwritten(server, tmp_path):
    access, _, _, _ = server
    archive = tmp_path / "backup.zip"
    backup(access.root, archive)
    original = archive.read_bytes()
    with pytest.raises(FileExistsError):
        backup(access.root, archive)
    assert archive.read_bytes() == original
    with pytest.raises(FileExistsError):
        restore(archive, access.root)


@pytest.mark.parametrize("tamper", ["checksum", "missing", "traversal", "duplicate", "size"])
def test_restore_rejects_corrupt_or_unsafe_archives_before_publishing(server, tmp_path, tamper):
    access, _, path, _ = server
    original = tmp_path / "original.zip"
    backup(access.root, original)
    with zipfile.ZipFile(original) as source:
        payloads = {name: source.read(name) for name in source.namelist()}
    name = f"{path.name}/project.sqlite3"
    manifest = json.loads(payloads["manifest.json"])
    if tamper == "checksum":
        payloads[name] = b"corrupt database"
    elif tamper == "missing":
        del payloads[name]
    elif tamper == "traversal":
        payloads["../escaped/project.sqlite3"] = payloads.pop(name)
        manifest["sha256"]["../escaped/project.sqlite3"] = manifest["sha256"].pop(name)
    payloads["manifest.json"] = json.dumps(manifest).encode()
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as output:
        for key, value in payloads.items():
            output.writestr(key, value)
        if tamper == "duplicate":
            with pytest.warns(UserWarning, match="Duplicate"):
                output.writestr("manifest.json", payloads["manifest.json"])
    destination = tmp_path / "not-published"
    with pytest.raises(ValueError):
        restore(archive, destination, max_bytes=1 if tamper == "size" else 10 * 1024**3)
    assert not destination.exists()
    assert not (tmp_path / "escaped").exists()


def test_backup_refuses_missing_registered_projects_and_broken_report_references(server, tmp_path):
    access, _, path, _ = server
    with ProjectStore(path).connection() as db:
        db.execute("DELETE FROM runs")
    with pytest.raises(ValueError, match="missing saved result"):
        backup(access.root, tmp_path / "broken.zip")
    assert not (tmp_path / "broken.zip").exists()
    (path / "project.sqlite3").rename(path / "moved.sqlite3")
    with pytest.raises(ValueError, match="missing a registered"):
        backup(access.root, tmp_path / "missing.zip")


def test_sqlite_full_rolls_back_an_actual_failed_write(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path / "bounded")
    doc = empty_project("Before full")
    store.save(doc, 0)
    original_connection = store.connection

    @contextmanager
    def bounded_connection():
        with original_connection() as db:
            # SQLite clamps this to the current page count, preventing growth.
            db.execute("PRAGMA max_page_count=1")
            yield db

    monkeypatch.setattr(store, "connection", bounded_connection)
    changed = deepcopy(doc)
    changed["name"] = "X" * (2 * 1024 * 1024)
    with pytest.raises(sqlite3.OperationalError) as error:
        store.save(changed, 1)
    assert error.value.sqlite_errorcode == sqlite3.SQLITE_FULL
    assert store.load()[0] == doc
    assert verify_database(store.path)["versions"] == 1


def test_process_death_discards_uncommitted_changes(tmp_path):
    store = ProjectStore(tmp_path / "crash")
    doc = empty_project("Before process death")
    store.save(doc, 0)
    script = """
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('BEGIN IMMEDIATE')
db.execute('DELETE FROM versions')
db.execute('DELETE FROM audit')
print('transaction-open', flush=True)
sys.stdin.read()
"""
    with subprocess.Popen(  # noqa: S603 - fixed test script and interpreter
        [sys.executable, "-c", script, str(store.path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "transaction-open"
        process.kill()
        process.wait(timeout=10)
    assert store.load()[0] == doc
    assert verify_database(store.path)["versions"] == 1


@pytest.mark.parametrize(
    "damage",
    ["dataset_content", "dataset_missing", "result_identity", "owner_missing", "schema_version"],
)
def test_logical_corruption_prevents_successful_backup(server, tmp_path, damage):
    access, _, path, _ = server
    if damage in {"owner_missing", "schema_version"}:
        with access.transaction() as db:
            db.execute(
                "DELETE FROM members"
                if damage == "owner_missing"
                else "UPDATE schema_version SET version=999"
            )
    else:
        with ProjectStore(path).connection() as db:
            statement = {
                "dataset_content": "UPDATE datasets SET rows_json='[]'",
                "dataset_missing": "DELETE FROM datasets",
                "result_identity": 'UPDATE runs SET snapshot=\'{"id":"different"}\'',
            }[damage]
            db.execute(statement)
    with pytest.raises(ValueError):
        backup(access.root, tmp_path / "invalid.zip")
    assert not (tmp_path / "invalid.zip").exists()


def test_operator_cli_lists_verified_identities_and_restores_snapshot(
    server, tmp_path, monkeypatch, capsys
):
    from server_operations import main

    access, actor, _, _ = server
    archive, destination = tmp_path / "cli.zip", tmp_path / "cli-restored"
    monkeypatch.setattr(
        sys, "argv", ["server_operations", "identities", "--root", str(access.root)]
    )
    main()
    assert json.loads(capsys.readouterr().out)[0]["subject"] == actor.subject
    monkeypatch.setattr(
        sys,
        "argv",
        ["server_operations", "backup", "--root", str(access.root), "--destination", str(archive)],
    )
    main()
    original = json.loads(capsys.readouterr().out)
    monkeypatch.setattr(
        sys,
        "argv",
        ["server_operations", "restore", str(archive), "--destination", str(destination)],
    )
    main()
    assert json.loads(capsys.readouterr().out) == original
