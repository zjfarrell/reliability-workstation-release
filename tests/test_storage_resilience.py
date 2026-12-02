"""Real overlapping writes, transaction rollback, and backup recovery."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pandas as pd
import pytest

from projects import ProjectStore, SaveConflict, import_project_archive, new_project

pytestmark = pytest.mark.concurrency


def saved_store(tmp_path):
    store = ProjectStore(tmp_path / "project")
    document = new_project(
        "Concurrent lab", pd.DataFrame({"Time": [10.0, 20.0, 30.0], "Status": ["Failed"] * 3})
    )
    revision, _ = store.save(document, 0)
    return store, document, revision


def test_simultaneous_writers_have_exactly_one_winner(tmp_path):
    store, document, revision = saved_store(tmp_path)
    barrier = Barrier(2)

    def write(name):
        candidate = deepcopy(document)
        candidate["name"] = name
        barrier.wait(timeout=10)
        try:
            store.save(candidate, revision)
            return name
        except SaveConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, ["Engineer A", "Engineer B"]))
    winners = [name for name in results if name is not None]
    assert len(winners) == 1
    saved, current, _ = store.load()
    assert saved["name"] == winners[0]
    assert current == revision + 1
    assert len(store.history()) == 2


def test_failure_between_dataset_and_document_write_rolls_back(tmp_path):
    store, document, revision = saved_store(tmp_path)
    with store.connection() as db:
        db.execute(
            "CREATE TRIGGER simulate_disk_full BEFORE INSERT ON versions BEGIN SELECT RAISE(ABORT, 'disk full'); END"
        )
    changed = deepcopy(document)
    changed["datasets"][0]["rows"][0]["Time"] = 123.0
    with pytest.raises(sqlite3.IntegrityError, match="disk full"):
        store.save(changed, revision)
    assert store.load()[0] == document
    with store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM datasets").fetchone()[0] == 1


def test_backup_during_writes_restores_a_consistent_revision(tmp_path):
    store, document, revision = saved_store(tmp_path)
    barrier = Barrier(2)

    def write():
        barrier.wait(timeout=10)
        current = revision
        for index in range(5):
            changed = deepcopy(document)
            changed["name"] = f"Revision {index}"
            changed["datasets"][0]["rows"][0]["Time"] = 100.0 + index
            current, _ = store.save(changed, current)

    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(write)
        barrier.wait(timeout=10)
        archive = store.export()
        pending.result(timeout=20)
    restored = ProjectStore(import_project_archive(archive))
    recovered, version, _ = restored.load()
    assert recovered == store.load(version)[0]
    with restored.connection() as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert json.loads(json.dumps(recovered)) == recovered
