"""Check all Pyrefly findings without allowing existing diagnostic counts to grow.

Pyrefly 1.3's native concise-description baseline matches repeated findings as a
set. This additional multiset check also catches an extra occurrence of an already
known diagnostic. Baseline updates are explicit reviewable changes, never CI steps.
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "quality/pyrefly-baseline.json"


class Diagnostic(TypedDict):
    path: str
    name: str
    concise_description: str


def counts(errors: list[Diagnostic]) -> Counter[tuple[str, str, str]]:
    return Counter((e["path"], e["name"], e["concise_description"]) for e in errors)


def main() -> None:
    result = subprocess.run(
        ["pyrefly", "check", "--baseline-error-level=error", "--output-format=json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise SystemExit(result.stderr)
    try:
        current = counts(json.loads(result.stdout)["errors"])
        known = counts(json.loads(BASELINE.read_text())["errors"])
    except (ValueError, KeyError, OSError) as exc:
        raise SystemExit(
            f"Type check did not produce valid evidence: {exc}\n{result.stderr}"
        ) from exc
    added, removed = current - known, known - current
    for (path, name, description), count in added.items():
        print(f"NEW ({count}) {path}: {name}: {description}")
    if removed:
        print(
            f"{sum(removed.values())} resolved type findings: regenerate the baseline to remove stale debt."
        )
    if added or removed:
        raise SystemExit(1)
    print(f"Pyrefly: no new errors; {sum(known.values())} explicitly recorded legacy findings.")


if __name__ == "__main__":
    main()
