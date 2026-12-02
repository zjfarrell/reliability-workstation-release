import os

import pytest
from hypothesis import settings

settings.register_profile("ci", derandomize=True, deadline=None)
# A one-off deep run before a release: HYPOTHESIS_PROFILE=thorough.
settings.register_profile("thorough", max_examples=2000, deadline=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


@pytest.fixture(autouse=True)
def isolated_projects(tmp_path, monkeypatch):
    monkeypatch.setenv("RELIABILITY_PROJECTS_DIR", str(tmp_path / "projects"))


@pytest.fixture(autouse=True)
def immediate_fit_transport(monkeypatch):
    # AppTest does not advance fragment timers. Existing presentation tests use
    # an immediate transport, while lifecycle/browser tests exercise processes.
    try:
        from fit_fakes import ImmediateJobs
    except ModuleNotFoundError as missing:
        # The mutation-testing copy holds only reliability_core and its tests.
        if missing.name != "fit_jobs":
            raise
        return None

    jobs = ImmediateJobs()
    monkeypatch.setattr("fit_jobs_ui.service", lambda _root: jobs)
    return jobs
