"""Run with ``uv run python -m quality <check|test|web|browser|security|mutation>``."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "quality-results"


def run(*args: str) -> None:
    print("+ " + " ".join(args), flush=True)
    subprocess.run(args, cwd=ROOT, check=True)


def manifest() -> None:
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))
    packages = {
        dist.metadata["Name"]: dist.version
        for dist in importlib.metadata.distributions()
        if dist.metadata["Name"]
    }
    (RESULTS / "environment.json").write_text(
        json.dumps(
            {
                "created_at": datetime.now(UTC).isoformat(),
                "revision": revision,
                "dirty_worktree": dirty,
                "python": platform.python_version(),
                "platform": platform.platform(),
                "lock_sha256": hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest(),
                "packages": dict(sorted(packages.items())),
            },
            indent=2,
        )
        + "\n"
    )


def npm(*args: str) -> None:
    """npm from PATH, or NPM_CLI pointing at npm-cli.js for Node installs without npm on PATH."""
    cli = os.environ.get("NPM_CLI")
    executable = shutil.which("npm")
    if cli:
        run(node(), cli, *args)
    elif executable:
        run(executable, *args)
    else:
        raise SystemExit(
            "Install npm, or set NPM_CLI to npm-cli.js, to audit the web dependencies."
        )


def node() -> str:
    found = os.environ.get("RELIABILITY_NODE") or shutil.which("node")
    if not found:
        raise SystemExit("Install Node 22.13 or later, or set RELIABILITY_NODE.")
    return found


def web() -> None:
    """Type check, lint, test with coverage thresholds, build, and audit runtime dependencies."""
    run(node(), "node_modules/typescript/bin/tsc", "--noEmit")
    run(node(), "node_modules/eslint/bin/eslint.js", "--max-warnings", "0", ".")
    tests = sorted(
        str(path.relative_to(ROOT)) for path in (ROOT / "tests/integration-web").glob("*.test.ts")
    )
    run(
        node(),
        "--import",
        "tsx",
        "--test",
        "--experimental-test-coverage",
        "--test-coverage-exclude=tests/**",
        "--test-coverage-exclude=node_modules/**",
        "--test-coverage-lines=90",
        "--test-coverage-branches=80",
        "--test-reporter=spec",
        "--test-reporter-destination=stdout",
        "--test-reporter=junit",
        "--test-reporter-destination=quality-results/web-tests.xml",
        *tests,
    )
    run(
        node(),
        "node_modules/vite/bin/vite.js",
        "build",
        "--outDir",
        str(RESULTS / "web-dist"),
        "--emptyOutDir",
    )
    npm("audit", "--omit=dev", "--audit-level=high")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["check", "test", "web", "browser", "security", "mutation", "manifest"]
    )
    command = parser.parse_args().command
    RESULTS.mkdir(exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(RESULTS / "matplotlib"))
    os.environ["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), str(RESULTS / "tools"), os.environ.get("PATH", "")]
    )
    manifest()
    uv = shutil.which("uv")
    if command != "manifest" and not uv:
        raise SystemExit("Install uv before running quality checks.")
    if command == "check":
        run("uv", "lock", "--check")
        exported = subprocess.check_output(
            [
                "uv",
                "export",
                "--locked",
                "--no-default-groups",
                "--no-emit-project",
                "--no-header",
                "--format",
                "requirements.txt",
            ],
            cwd=ROOT,
        )
        if exported != (ROOT / "requirements.txt").read_bytes():
            raise SystemExit(
                "requirements.txt is stale; regenerate it using the command in docs/QUALITY.md."
            )
        run("ruff", "format", "--check", ".")
        run("ruff", "check", ".")
        run(sys.executable, "-m", "quality.typecheck")
        run("deptry", ".")
        run("lint-imports")
        run("vulture")
    elif command == "test":
        run(
            sys.executable,
            "-m",
            "pytest",
            "-m",
            "not browser",
            # Parallel workers in random order expose tests that depend on each other.
            "-n",
            "auto",
            "--cov",
            "--cov-report=term:skip-covered",
            "--cov-report=xml:quality-results/coverage.xml",
            "--cov-report=json:quality-results/coverage.json",
            "--junitxml=quality-results/tests.xml",
        )
        run(sys.executable, "-m", "quality.coverage_gate")
    elif command == "web":
        web()
    elif command == "browser":
        run(
            sys.executable,
            "-m",
            "pytest",
            "tests/browser",
            "--browser",
            "chromium",
            "--tracing",
            "retain-on-failure",
            "--output",
            "quality-results/browser",
            "--junitxml=quality-results/browser.xml",
        )
        # The React workstation is what ships, so it is also checked in Firefox and WebKit.
        run(
            sys.executable,
            "-m",
            "pytest",
            "tests/browser/web",
            "--browser",
            "firefox",
            "--browser",
            "webkit",
            "--tracing",
            "retain-on-failure",
            "--output",
            "quality-results/browser-other",
            "--junitxml=quality-results/browser-other.xml",
        )
    elif command == "security":
        run(sys.executable, "-m", "quality.test_rules")
        run(
            "gitleaks",
            "git",
            "--redact",
            "--log-opts=--all",
            "--report-format=json",
            "--report-path=quality-results/secrets-history.json",
            ".",
        )
        run(
            "gitleaks",
            "dir",
            "--redact",
            "--report-format=json",
            "--report-path=quality-results/secrets-working-tree.json",
            ".",
        )
        run(
            "uv",
            "export",
            "--quiet",
            "--locked",
            "--no-default-groups",
            "--no-emit-project",
            "--format",
            "requirements.txt",
            "--output-file",
            "quality-results/runtime.txt",
        )
        run(
            "uv",
            "export",
            "--quiet",
            "--locked",
            "--all-groups",
            "--no-emit-project",
            "--format",
            "requirements.txt",
            "--output-file",
            "quality-results/development.txt",
        )
        run(
            "uv",
            "export",
            "--quiet",
            "--locked",
            "--no-default-groups",
            "--no-emit-project",
            "--format",
            "cyclonedx1.5",
            "--output-file",
            "quality-results/sbom.json",
        )
        for target in ("runtime", "development"):
            run(
                "pip-audit",
                "--disable-pip",
                "--no-deps",
                "-r",
                f"quality-results/{target}.txt",
                "--format=json",
                "--output",
                f"quality-results/audit-{target}.json",
            )
        run(
            "uv",
            "tool",
            "run",
            "--from",
            "semgrep==1.179.0",
            "semgrep",
            "scan",
            "--config",
            "quality/semgrep.yml",
            "--metrics=off",
            "--disable-version-check",
            "--error",
            "--strict",
            "--json-output",
            "quality-results/semgrep.json",
            ".",
        )
        run(
            "trivy",
            "fs",
            "--scanners",
            "vuln,misconfig",
            "--severity",
            "HIGH,CRITICAL",
            "--exit-code",
            "1",
            "--skip-dirs",
            ".venv,mutants,quality-results",
            "--format",
            "json",
            "--output",
            "quality-results/trivy.json",
            ".",
        )
    elif command == "mutation":
        # Explicit names force reevaluation when tests change but source does not.
        run("mutmut", "run", "reliability_core.*")
        run("mutmut", "results")
    elif command != "manifest":
        raise AssertionError(command)


if __name__ == "__main__":
    main()
