"""Bounded, restart-aware fit workers; scratch records never replace project saves."""

from __future__ import annotations

import atexit
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

MAX_WORKERS = 2
TIMEOUT_SECONDS = 600
MAX_JSON_BYTES = 20_000_000
ROOT = Path(__file__).resolve().parent


def write_json(path: Path, value: Any) -> None:
    content = json.dumps(value, allow_nan=False)
    if len(content.encode()) > MAX_JSON_BYTES:
        raise ValueError("The analysis record exceeds the supported size.")
    temporary = path.with_suffix(".tmp")
    temporary.write_text(content)
    temporary.replace(path)


def read_json(path: Path) -> Any:
    if path.stat().st_size > MAX_JSON_BYTES:
        raise ValueError("The analysis record exceeds the supported size.")
    return json.loads(path.read_text())


def scope_key(project: str, analysis: str, workspace: str, actor: str) -> str:
    return hashlib.sha256(json.dumps([project, analysis, workspace, actor]).encode()).hexdigest()


@dataclass
class Job:
    id: str
    scope: str
    fingerprint: str
    state: str
    started: float
    total: int
    completed: int = 0
    model: str = "Starting calculation"
    message: str = ""


def read_job(path: Path) -> Job:
    job = Job(**read_json(path))
    if (
        job.scope != path.parent.name
        or len(job.id) != 32
        or any(c not in "0123456789abcdef" for c in job.id)
        or job.state
        not in {
            "running",
            "succeeded",
            "applied",
            "failed",
            "timed_out",
            "cancelled",
            "interrupted",
        }
        or not 1 <= job.total <= 24
    ):
        raise ValueError("Invalid calculation status record.")
    return job


def launch_worker(directory: Path, timeout: float) -> subprocess.Popen[bytes]:
    env = {
        **os.environ,
        **{
            name: "1"
            for name in (
                "OMP_NUM_THREADS",
                "OPENBLAS_NUM_THREADS",
                "MKL_NUM_THREADS",
                "VECLIB_MAXIMUM_THREADS",
                "NUMEXPR_NUM_THREADS",
            )
        },
    }

    return subprocess.Popen(  # noqa: S603 - fixed interpreter/module; JSON inputs, no shell
        [
            sys.executable,
            "-m",
            "fit_worker",
            str(directory),
            str(os.getpid()),
            str(timeout),
        ],
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class FitJobs:
    """One owner per data root, two processes, one latest record per analysis/user.

    The UI authorizes project access before every operation. Workers receive only
    JSON calculation inputs and can write only scratch output through this protocol.
    This is process isolation for cancellation, not an operating-system sandbox.
    """

    def __init__(self, root: Path, *, limit: int = MAX_WORKERS, timeout: float = TIMEOUT_SECONDS):
        self.root = root
        self.limit = limit
        self.timeout = timeout
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lease = (root / "service.lock").open("a")
        try:
            fcntl.flock(self._lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._lease.close()
            raise ValueError("Another application process owns the analysis workers.") from None
        self._lock = threading.RLock()
        self._running: dict[str, tuple[subprocess.Popen[bytes], float]] = {}
        self._jobs: dict[str, Job] = {}
        self._closed = threading.Event()
        try:
            for path in root.glob("*/status.json"):
                try:
                    self._directory(path.parent.name)
                except ValueError:
                    continue
                try:
                    job = read_job(path)
                except (OSError, ValueError, TypeError):
                    job = Job(
                        uuid4().hex,
                        path.parent.name,
                        "",
                        "failed",
                        time.time(),
                        1,
                        message="The previous calculation record is damaged. Run the analysis again; saved project results are unchanged.",
                    )
                if job.state == "running":
                    job.state = "interrupted"
                    job.message = (
                        "The application restarted before this run finished. Run it again."
                    )
                self._save(job)
        except OSError:
            self._lease.close()
            raise
        self._monitor = threading.Thread(target=self._watch, daemon=True, name="fit-monitor")
        self._monitor.start()
        atexit.register(self.close)

    def _directory(self, scope: str) -> Path:
        if len(scope) != 64 or any(c not in "0123456789abcdef" for c in scope):
            raise ValueError("Invalid analysis scope.")
        return self.root / scope

    def _save(self, job: Job) -> None:
        self._jobs[job.scope] = replace(job)
        write_json(self._directory(job.scope) / "status.json", asdict(job))

    def status(self, scope: str) -> Job | None:
        with self._lock:
            path = self._directory(scope) / "status.json"
            job = self._jobs.get(scope)
            if job is None and path.exists():
                job = read_job(path)
                self._jobs[scope] = job
            return replace(job) if job else None

    def submit(self, scope: str, fingerprint: str, request: dict[str, Any]) -> Job:
        with self._lock:
            if self._closed.is_set():
                raise ValueError("Analysis workers are shutting down. Reopen the application.")
            previous = self.status(scope)
            if previous and previous.state == "running":
                raise ValueError(
                    "This analysis is already running. Cancel it before starting again."
                )
            if len(self._running) >= self.limit:
                raise ValueError("Both analysis workers are busy. Try again after a run finishes.")
            models = request["settings"]["models"]
            if not models or len(models) > 24 or len(request["rows"]) > 10000:
                raise ValueError("Select supported models and at most 10,000 input rows.")
            directory = self._directory(scope)
            directory.mkdir(exist_ok=True, mode=0o700)
            job = Job(uuid4().hex, scope, fingerprint, "running", time.time(), len(models))
            if previous:
                shutil.rmtree(directory / previous.id, ignore_errors=True)
            directory = directory / job.id
            directory.mkdir(mode=0o700)
            write_json(directory / "request.json", {**request, "id": job.id})
            try:
                self._save(job)
                process = launch_worker(directory, self.timeout)
            except OSError:
                job.state = "failed"
                job.message = "The calculation worker could not start. Try again."
                self._save(job)
                return job
            self._running[scope] = (process, time.monotonic())
            return job

    @staticmethod
    def _stop(process: subprocess.Popen[bytes]) -> None:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)

    def cancel(self, scope: str, job_id: str) -> None:
        with self._lock:
            job = self.status(scope)
            if job is None or job.id != job_id or job.state != "running":
                return
            running = self._running.pop(scope, None)
            if running:
                self._stop(running[0])
            job.state, job.message = (
                "cancelled",
                "Analysis cancelled. Your saved results are unchanged.",
            )
            self._save(job)

    def result(self, scope: str, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self.status(scope)
            if job is None or job.id != job_id or job.state != "succeeded":
                raise ValueError("This completed calculation is no longer available.")
            output = read_json(self._directory(scope) / job_id / "result.json")
            if output["id"] != job_id:
                raise ValueError("The calculation record does not match this run.")
            return output

    def acknowledge(self, scope: str, job_id: str) -> None:
        with self._lock:
            job = self.status(scope)
            if job and job.id == job_id and job.state == "succeeded":
                job.state = "applied"
                self._save(job)
                # The immutable project snapshot is now the durable result.
                for name in ("request.json", "result.json", "progress.json"):
                    (self._directory(scope) / job_id / name).unlink(missing_ok=True)

    def _tick(self) -> None:
        with self._lock:
            for scope, (process, started) in list(self._running.items()):
                job = self.status(scope)
                if job is None:
                    self._stop(process)
                    del self._running[scope]
                    continue
                directory = self._directory(scope) / job.id
                try:
                    progress = directory / "progress.json"
                    if progress.exists():
                        value = read_json(progress)
                        if value["id"] == job.id:
                            job.completed, job.model = value["completed"], value["model"]
                    code = process.poll()
                    if time.monotonic() - started >= self.timeout or code == 124:
                        self._stop(process)
                        job.state = "timed_out"
                        job.message = "The calculation reached its time limit. Try fewer models or different fitting options."
                    elif code is not None:
                        output = read_json(directory / "result.json") if code == 0 else None
                        if output and output["id"] == job.id:
                            job.state = "failed" if output.get("error") else "succeeded"
                            job.message = output.get("error", "Calculation complete.")
                            job.completed = job.total
                        else:
                            job.state, job.message = (
                                "failed",
                                "The calculation worker stopped unexpectedly. Your saved results are unchanged.",
                            )
                    self._save(job)
                except (OSError, ValueError, KeyError, TypeError):
                    self._stop(process)
                    job.state, job.message = (
                        "failed",
                        "The calculation record could not be saved or read. Your saved results are unchanged.",
                    )
                    # On a full disk the previous running record survives and is
                    # classified as interrupted when the application next starts.
                    try:
                        self._save(job)
                    except OSError:
                        pass
                if job.state != "running":
                    del self._running[scope]

    def _watch(self) -> None:
        while not self._closed.wait(0.25):
            self._tick()

    def close(self) -> None:
        with self._lock:
            if self._closed.is_set():
                return
            self._closed.set()
            for scope, (process, _) in self._running.items():
                self._stop(process)
                job = self.status(scope)
                if job:
                    job.state, job.message = (
                        "interrupted",
                        "The application stopped during this run. Run it again.",
                    )
                    try:
                        self._save(job)
                    except OSError:
                        pass
            self._running.clear()
            fcntl.flock(self._lease, fcntl.LOCK_UN)
            self._lease.close()
        self._monitor.join(timeout=2)
        atexit.unregister(self.close)


_services: dict[Path, FitJobs] = {}
_services_lock = threading.Lock()


def service(root: Path) -> FitJobs:
    root = root.resolve() / ".fit-jobs"
    with _services_lock:
        if root not in _services:
            _services[root] = FitJobs(root)
        return _services[root]
