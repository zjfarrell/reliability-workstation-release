"""JSON-only calculation subprocess; no Streamlit or project storage access."""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fit_jobs import read_json, write_json


def calculate(request: dict[str, Any], progress: Callable[[int, str], None]) -> dict[str, Any]:
    import pandas as pd

    from estimates import parse_percentiles
    from result_records import build_provenance
    from snapshots import pack

    build = build_provenance()
    settings = request["settings"]
    data = pd.DataFrame(request["rows"])
    if request["workspace"] == "life":
        from analysis import fit_models
        from fitting import FIT_DEFAULTS

        result = fit_models(
            data,
            settings["models"],
            settings["confidence"] / 100,
            quantiles=parse_percentiles(settings["life_percentiles"]),
            **{key: settings.get(key, value) for key, value in FIT_DEFAULTS.items()},
            progress=progress,
        )
    elif request["workspace"] in {"alt", "alt_dual"}:
        from alt import fit_alt

        result = fit_alt(
            data,
            settings["models"],
            settings["confidence"] / 100,
            settings["stress_unit"],
            settings["optimizer"],
            stress_unit2=settings.get("stress_unit2")
            if request["workspace"] == "alt_dual"
            else None,
            progress=progress,
        )
    else:
        raise ValueError("Unsupported background calculation.")
    payload = {**pack(result), "build_provenance": build}
    return {"id": request["id"], "result": payload, "evidence": request["evidence"]}


def guard(parent: int, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while True:
        if os.getppid() != parent or time.monotonic() >= deadline:
            os._exit(124)  # Hard stop even when the optimizer never yields.
        time.sleep(0.2)


def main() -> None:
    directory, parent, timeout = Path(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
    threading.Thread(target=guard, args=(parent, timeout), daemon=True).start()
    # POSIX CPU limit backs up the wall-clock guardian if Python cannot run it.
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (math.ceil(timeout), math.ceil(timeout) + 1))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (4 * 1024**3, 4 * 1024**3))
    request = read_json(directory / "request.json")

    def progress(completed: int, model: str) -> None:
        write_json(
            directory / "progress.json",
            {"id": request["id"], "completed": completed, "model": model},
        )

    try:
        output = calculate(request, progress)
    except ValueError as exc:
        output = {"id": request["id"], "error": str(exc)}
    except Exception:  # noqa: BLE001 - any failure becomes a sanitized result for the UI.
        # Do not expose internal paths or traces through the engineering UI.
        output = {
            "id": request["id"],
            "error": "The calculation failed. Your saved results are unchanged. Try different fitting options.",
        }
    write_json(directory / "result.json", output)


if __name__ == "__main__":
    main()
