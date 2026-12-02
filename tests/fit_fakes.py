"""Immediate transport for existing presentation tests; real workers tested separately."""

import time
from dataclasses import replace
from uuid import uuid4

from fit_jobs import Job
from fit_worker import calculate


class ImmediateJobs:
    def __init__(self):
        self.jobs = {}
        self.outputs = {}

    def submit(self, scope, fingerprint, request):
        job = Job(
            uuid4().hex,
            scope,
            fingerprint,
            "running",
            time.time(),
            len(request["settings"]["models"]),
        )
        self.jobs[scope] = job
        try:
            self.outputs[job.id] = calculate({**request, "id": job.id}, lambda *_: None)
            job.state = "succeeded"
        except ValueError as exc:
            job.state, job.message = "failed", str(exc)
        return job

    def status(self, scope):
        job = self.jobs.get(scope)
        return replace(job) if job else None

    def result(self, scope, job_id):
        assert self.jobs[scope].id == job_id
        return self.outputs[job_id]

    def acknowledge(self, scope, job_id):
        assert self.jobs[scope].id == job_id
        self.jobs[scope].state = "applied"

    def cancel(self, scope, job_id):
        assert self.jobs[scope].id == job_id
        self.jobs[scope].state = "cancelled"
        self.jobs[scope].message = "Analysis cancelled. Your saved results are unchanged."
