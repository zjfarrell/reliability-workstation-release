"""Install checksum-pinned scanners into quality-results/tools (no system changes)."""

from __future__ import annotations

import hashlib
import io
import platform
import tarfile
import urllib.request
from pathlib import Path

TOOLS = {
    "gitleaks": {
        "repository": "gitleaks/gitleaks",
        "version": "8.30.1",
        "Darwin-arm64": (
            "gitleaks_8.30.1_darwin_arm64.tar.gz",
            "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
        ),
        "Linux-x86_64": (
            "gitleaks_8.30.1_linux_x64.tar.gz",
            "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
        ),
    },
    "trivy": {
        "repository": "aquasecurity/trivy",
        "version": "0.75.0",
        "Darwin-arm64": (
            "trivy_0.75.0_macOS-ARM64.tar.gz",
            "4a77108cccf8e55c8d6823e1e759939a622277e66cd0daa3c1fc621ed69e4568",
        ),
        "Linux-x86_64": (
            "trivy_0.75.0_Linux-64bit.tar.gz",
            "c6e65abddb348e25f10549df887045629cf28cc72453cd1c63acb717316b3f3f",
        ),
    },
}


def main() -> None:
    host = f"{platform.system()}-{platform.machine()}"
    destination = Path(__file__).resolve().parents[1] / "quality-results" / "tools"
    destination.mkdir(parents=True, exist_ok=True)
    for name, spec in TOOLS.items():
        asset = spec.get(host)
        if not isinstance(asset, tuple):
            raise SystemExit(
                f"No verified {name} binary recorded for {host}. Add its official checksum first."
            )
        filename, digest = asset
        url = f"https://github.com/{spec['repository']}/releases/download/v{spec['version']}/{filename}"
        with urllib.request.urlopen(url, timeout=120) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"Checksum mismatch for {name}; refusing to install.")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            member = archive.getmember(name)
            if not member.isfile():
                raise SystemExit(f"Unexpected archive entry for {name}.")
            stream = archive.extractfile(member)
            if stream is None:
                raise SystemExit(f"Missing binary for {name}.")
            target = destination / name
            target.write_bytes(stream.read())
            target.chmod(0o755)
        print(f"Installed {name} {spec['version']} (SHA-256 verified)")


if __name__ == "__main__":
    main()
