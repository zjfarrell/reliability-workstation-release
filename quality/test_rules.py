"""Validate security-rule positive and negative controls without executing them."""

from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from quality.__main__ import ROOT, run


def main() -> None:
    with TemporaryDirectory(prefix="reliability-rules-") as directory:
        target = Path(directory)
        copyfile(ROOT / "quality/semgrep.yml", target / "project_ui.yml")
        copyfile(ROOT / "quality/semgrep.fixture", target / "project_ui.py")
        copyfile(ROOT / "quality/semgrep-node.fixture", target / "project_ui.ts")
        run(
            "uv",
            "tool",
            "run",
            "--from",
            "semgrep==1.179.0",
            "semgrep",
            "--test",
            "--metrics=off",
            "--disable-version-check",
            str(target),
        )


if __name__ == "__main__":
    main()
