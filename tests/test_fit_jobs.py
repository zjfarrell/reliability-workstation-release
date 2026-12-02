"""Worker limits, isolation, hard cancellation and restart recovery."""

import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any
from unittest.mock import create_autospec

import pytest

from analysis import fit_models, sample_data
from fit_jobs import FitJobs, Job, read_json, scope_key, write_json
from fit_worker import calculate
from projects import DEFAULT_SETTINGS, frame_rows
from result_records import evidence_record
from snapshots import unpack


def request(workspace="life") -> dict[str, Any]:
    from alt import ALT_SETTINGS, DUAL_SETTINGS, alt_example, dual_example

    data, settings = {
        "life": (sample_data, {**DEFAULT_SETTINGS, "models": ["Weibull", "Exponential"]}),
        "alt": (alt_example, {**ALT_SETTINGS, "models": ["Weibull / Exponential"]}),
        "alt_dual": (dual_example, {**DUAL_SETTINGS, "models": ["Weibull / Dual Power"]}),
    }[workspace]
    return {
        "id": "test",
        "workspace": workspace,
        "rows": frame_rows(data()),
        "settings": settings,
        "evidence": evidence_record({"engineering_evidence": {"origin": "Synthetic"}}),
    }


def wait_for(manager, scope, state=None):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job = manager.status(scope)
        if job is not None and (job.state == state if state else job.state != "running"):
            return job
        time.sleep(0.03)
    pytest.fail(f"Worker did not finish: {manager.status(scope)}")


@pytest.fixture
def scope():
    return scope_key("project", "analysis", "life", "alice")


@pytest.fixture
def manager(tmp_path):
    jobs = FitJobs(tmp_path / "jobs")
    yield jobs
    jobs.close()


def sleeping_worker(directory, timeout):
    return subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@pytest.mark.parametrize("workspace", ["life", "alt", "alt_dual"])
def test_json_worker_matches_direct_calculation(workspace):
    data = request(workspace)
    steps = []
    output = calculate(data, lambda done, model: steps.append((done, model)))
    result = unpack(output["result"])
    assert set(result.fits) == set(data["settings"]["models"])
    assert steps[0] == (0, data["settings"]["models"][0])
    assert steps[-1][0] == len(data["settings"]["models"])
    assert output["evidence"]["engineering_evidence"]["origin"] == "Synthetic"
    assert output["result"]["build_provenance"]["python"]


def test_real_process_result_survives_service_restart(tmp_path, scope):
    root = tmp_path / "jobs"
    manager = FitJobs(root)
    try:
        job = manager.submit(scope, "inputs", request())
        assert wait_for(manager, scope).state == "succeeded"
        expected = manager.result(scope, job.id)
    finally:
        manager.close()
    reopened = FitJobs(root)
    try:
        assert reopened.result(scope, job.id) == expected
        assert unpack(expected["result"]).fits["Weibull"].distribution.alpha == pytest.approx(
            fit_models(sample_data(), ["Weibull"]).fits["Weibull"].distribution.alpha, rel=1e-10
        )
        reopened.acknowledge(scope, job.id)
        applied = reopened.status(scope)
        assert applied is not None and applied.state == "applied"
        assert not (root / scope / job.id / "request.json").exists()
        with pytest.raises(ValueError, match="no longer available"):
            reopened.result(scope, job.id)
    finally:
        reopened.close()


def test_capacity_duplicate_and_hard_cancellation(manager, scope, monkeypatch):
    monkeypatch.setattr("fit_jobs.launch_worker", sleeping_worker)
    job = manager.submit(scope, "inputs", request())
    with pytest.raises(ValueError, match="already running"):
        manager.submit(scope, "different", request())
    second_scope = scope_key("project", "analysis", "life", "bob")
    second = manager.submit(second_scope, "inputs", request())
    with pytest.raises(ValueError, match="busy"):
        manager.submit(scope_key("other", "analysis", "life", "alice"), "inputs", request())
    process = manager._running[scope][0]
    manager.cancel(scope, "wrong-id")
    assert process.poll() is None
    manager.cancel(scope, job.id)
    assert process.poll() is not None
    assert manager.status(scope).state == "cancelled"
    assert manager.status(second_scope).state == "running"
    manager.cancel(second_scope, second.id)
    manager.cancel(second_scope, second.id)
    replacement = manager.submit(scope, "different", request())
    assert replacement.id != job.id
    assert not (manager.root / scope / job.id).exists()


def test_deadline_kills_an_unresponsive_process(tmp_path, scope, monkeypatch):
    monkeypatch.setattr("fit_jobs.launch_worker", sleeping_worker)
    manager = FitJobs(tmp_path / "jobs", timeout=0.1)
    try:
        manager.submit(scope, "inputs", request())
        process = manager._running[scope][0]
        assert wait_for(manager, scope).state == "timed_out"
        assert process.poll() is not None
    finally:
        manager.close()


def test_restart_marks_abandoned_runs_interrupted(tmp_path, scope):
    root = tmp_path / "jobs"
    directory = root / scope
    directory.mkdir(parents=True)
    write_json(
        directory / "status.json", asdict(Job("a" * 32, scope, "inputs", "running", time.time(), 1))
    )
    manager = FitJobs(root)
    try:
        recovered = manager.status(scope)
        assert recovered is not None and recovered.state == "interrupted"
        assert "restarted" in recovered.message
        assert manager.status(scope_key("other", "analysis", "life", "alice")) is None
        with pytest.raises(ValueError, match="Invalid analysis scope"):
            manager.status("../escape")
        with pytest.raises(ValueError, match="Another application"):
            FitJobs(root)
    finally:
        manager.close()


def test_shutdown_stops_workers_and_records_interruption(manager, scope, monkeypatch):
    monkeypatch.setattr("fit_jobs.launch_worker", sleeping_worker)
    manager.submit(scope, "inputs", request())
    process = manager._running[scope][0]
    manager.close()
    assert process.poll() is not None
    assert manager.status(scope).state == "interrupted"
    with pytest.raises(ValueError, match="shutting down"):
        manager.submit(scope, "inputs", request())


@pytest.mark.parametrize(
    "payload", [None, {"id": "wrong"}, {"id": "correct", "error": "Invalid data"}]
)
def test_worker_failure_never_exposes_a_partial_result(manager, scope, monkeypatch, payload):
    def finish(directory, timeout):
        job_id = read_json(directory / "request.json")["id"]
        if payload:
            output = {**payload, "id": job_id if payload["id"] == "correct" else "wrong"}
            write_json(directory / "result.json", output)
        return subprocess.Popen([sys.executable, "-c", "pass"])

    monkeypatch.setattr("fit_jobs.launch_worker", finish)
    job = manager.submit(scope, "inputs", request())
    assert wait_for(manager, scope).state == "failed"
    with pytest.raises(ValueError, match="no longer available"):
        manager.result(scope, job.id)


def test_start_failure_and_rejected_limits(manager, scope, monkeypatch):
    def unavailable(*args):
        raise OSError("No processes")

    monkeypatch.setattr("fit_jobs.launch_worker", unavailable)
    assert manager.submit(scope, "inputs", request()).state == "failed"
    data = request()
    data["settings"]["models"] = []
    with pytest.raises(ValueError, match="supported models"):
        manager.submit(scope, "inputs", data)


def test_disk_failure_still_stops_worker_and_reports_terminal_status(manager, scope, monkeypatch):
    monkeypatch.setattr("fit_jobs.launch_worker", sleeping_worker)
    manager.submit(scope, "inputs", request())
    process = manager._running[scope][0]

    def full_disk(*args):
        raise OSError("No space")

    monkeypatch.setattr("fit_jobs.write_json", full_disk)
    assert wait_for(manager, scope).state == "failed"
    assert process.poll() is not None


def test_json_size_limit_and_unsupported_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr("fit_jobs.MAX_JSON_BYTES", 10)
    path = tmp_path / "data.json"
    with pytest.raises(ValueError, match="supported size"):
        write_json(path, "x" * 20)
    path.write_text('"' + "x" * 20 + '"')
    with pytest.raises(ValueError, match="supported size"):
        read_json(path)
    data = {**request(), "workspace": "unknown"}
    with pytest.raises(ValueError, match="Unsupported"):
        calculate(data, lambda *_: None)


def test_orphan_guard_exits_when_parent_is_gone(tmp_path):
    directory = tmp_path / "orphan"
    directory.mkdir()
    write_json(directory / "request.json", request())
    process = subprocess.Popen(  # noqa: S603 - fixed worker invocation
        [sys.executable, "-m", "fit_worker", str(directory), str(os.getpid() + 100000), "30"],
        cwd=Path(__file__).resolve().parents[1],
    )
    assert process.wait(timeout=10) == 124
    assert not (directory / "result.json").exists()


def test_damaged_journal_is_isolated_and_cannot_escape_scratch_root(tmp_path, scope):
    root = tmp_path / "jobs"
    directory = root / scope
    directory.mkdir(parents=True)
    status = asdict(Job("../outside", scope, "inputs", "running", time.time(), 1))
    write_json(directory / "status.json", status)
    outside = root / "outside"
    outside.mkdir()
    (outside / "keep").write_text("preserve")
    (outside / "status.json").write_text("bad record")
    manager = FitJobs(root)
    try:
        job = manager.status(scope)
        assert job is not None and job.state == "failed"
        assert "damaged" in job.message
        assert (outside / "keep").read_text() == "preserve"
    finally:
        manager.close()


def test_stale_worker_output_is_not_accepted(manager, scope, monkeypatch):
    monkeypatch.setattr("fit_jobs.launch_worker", sleeping_worker)
    job = manager.submit(scope, "inputs", request())
    directory = manager.root / scope / job.id
    write_json(directory / "progress.json", {"id": "earlier", "completed": 100, "model": "Wrong"})
    manager._tick()
    assert manager.status(scope).completed == 0
    # Corrupted progress terminates the job without accepting any result.
    (directory / "progress.json").write_text("partial")
    manager._tick()
    assert manager.status(scope).state == "failed"


def test_guard_deadline_exits_without_waiting_for_fit(tmp_path):
    from fit_jobs import ROOT

    directory = tmp_path / "deadline"
    directory.mkdir()
    write_json(directory / "request.json", request())
    process = subprocess.Popen(  # noqa: S603 - fixed worker invocation
        [sys.executable, "-m", "fit_worker", str(directory), str(os.getpid()), "0.05"],
        cwd=ROOT,
    )
    assert process.wait(timeout=10) == 124


@pytest.mark.parametrize(
    "error", [ValueError("Unsupported observations"), RuntimeError("private traceback")]
)
def test_worker_writes_safe_error_records(tmp_path, monkeypatch, error):
    import resource

    import fit_worker

    directory = tmp_path / "worker"
    directory.mkdir()
    write_json(directory / "request.json", request())

    class NoThread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            pass

    limits = []

    def fail(request, progress):
        progress(0, "Weibull")
        raise error

    monkeypatch.setattr(fit_worker.threading, "Thread", NoThread)
    monkeypatch.setattr(fit_worker, "calculate", fail)
    monkeypatch.setattr(resource, "setrlimit", lambda kind, values: limits.append((kind, values)))
    monkeypatch.setattr(sys, "argv", ["fit_worker", str(directory), str(os.getpid()), "600"])
    monkeypatch.setattr(sys, "platform", "linux")
    fit_worker.main()
    output = read_json(directory / "result.json")
    assert output["id"] == "test"
    assert output["error"] == (
        str(error)
        if isinstance(error, ValueError)
        else "The calculation failed. Your saved results are unchanged. Try different fitting options."
    )
    assert read_json(directory / "progress.json")["model"] == "Weibull"
    assert len(limits) == 2


def test_guard_checks_parent_and_deadline(monkeypatch):
    import fit_worker

    times = iter([0, 0, 2])
    monkeypatch.setattr(fit_worker.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(fit_worker.time, "sleep", lambda _: None)
    monkeypatch.setattr(fit_worker.os, "getppid", lambda: 10)

    def exited(code):
        raise SystemExit(code)

    monkeypatch.setattr(fit_worker.os, "_exit", exited)
    with pytest.raises(SystemExit) as stop:
        fit_worker.guard(10, 1)
    assert stop.value.code == 124


def test_cancellation_escalates_to_kill_for_unresponsive_worker():
    process = create_autospec(subprocess.Popen, instance=True)
    process.poll.return_value = None
    process.wait.side_effect = [subprocess.TimeoutExpired("worker", 1), -9]
    FitJobs._stop(process)
    process.terminate.assert_called_once()
    process.kill.assert_called_once()
    assert process.wait.call_count == 2
