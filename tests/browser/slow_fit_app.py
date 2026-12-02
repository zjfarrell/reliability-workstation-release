"""Test-only app entry point; production never reads a test-mode environment flag."""

import os
import runpy
import subprocess
import sys

import fit_jobs


def launch(directory, timeout):
    return subprocess.Popen(  # noqa: S603 - fixed test worker script
        [
            sys.executable,
            str(fit_jobs.ROOT / "tests/browser/slow_fit_worker.py"),
            str(directory),
            str(os.getpid()),
            str(timeout),
        ],
        cwd=fit_jobs.ROOT,
        env={
            **os.environ,
            "PYTHONPATH": str(fit_jobs.ROOT),
            "OPENBLAS_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
        },
    )


fit_jobs.launch_worker = launch
runpy.run_path(str(fit_jobs.ROOT / "app.py"), run_name="__main__")
