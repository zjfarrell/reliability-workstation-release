"""Test-only worker delay makes reconnect/cancel acceptance deterministic."""

import time

import fit_worker

_original = fit_worker.calculate


def delayed(request, progress):
    progress(0, request["settings"]["models"][0])
    time.sleep(8)
    return _original(request, progress)


fit_worker.calculate = delayed
fit_worker.main()
