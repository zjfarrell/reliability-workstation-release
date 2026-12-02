"""Keep the measured legacy branch floor and require stronger coverage in the core."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    report = json.loads((ROOT / "quality-results/coverage.json").read_text())
    total = report["totals"]
    branch = 100 * total["covered_branches"] / total["num_branches"]
    if branch < 84:
        raise SystemExit(f"Overall branch coverage {branch:.2f}% is below the initial 84% floor.")
    for source in (ROOT / "reliability_core").rglob("*.py"):
        relative = source.relative_to(ROOT).as_posix()
        if relative not in report["files"]:
            raise SystemExit(f"Coverage omitted {relative}.")
        summary = report["files"][relative]["summary"]
        branches = summary["num_branches"]
        percentage = 100 * summary["covered_branches"] / branches if branches else 100
        if percentage < 90:
            raise SystemExit(f"{relative}: {percentage:.2f}% branch coverage is below 90%.")
    print(f"Coverage policy passed: {branch:.2f}% overall branches; core modules at least 90%.")


if __name__ == "__main__":
    main()
