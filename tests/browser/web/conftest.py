"""React workstation browser tests start their own server with disposable project storage."""

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[3]


def node_binary() -> str:
    """Node 22.13+ from RELIABILITY_NODE or PATH; CI must provide one, local runs skip without it."""
    node = os.environ.get("RELIABILITY_NODE") or shutil.which("node")
    if node:
        return node
    if os.environ.get("CI"):
        pytest.fail("Node is required for the React workstation browser tests.")
    pytest.skip("Node is not available; set RELIABILITY_NODE to run the React workstation tests.")


class WorkstationServer:
    def __init__(self, tmp_path: Path):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            self.port = reservation.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.root = tmp_path
        self.process: subprocess.Popen[bytes] | None = None
        self.log = None
        self.env: dict[str, str] = {}

    def start(self) -> None:
        env = {
            **os.environ,
            "PORT": str(self.port),
            "RELIABILITY_WEB_DATA": str(self.root / "data"),
            "RELIABILITY_PYTHON": sys.executable,
            "MPLCONFIGDIR": str(self.root / "matplotlib"),
            **self.env,
        }
        self.log = (self.root / "workstation.log").open("a")
        self.process = subprocess.Popen(  # noqa: S603 - fixed Node entry point and disposable test server
            [node_binary(), "--import", "tsx", "services/project-api/server.ts"],
            cwd=ROOT,
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                pytest.fail((self.root / "workstation.log").read_text())
            try:
                with urllib.request.urlopen(self.url + "/api/health", timeout=1) as response:  # noqa: S310 - owned loopback test server
                    if response.status == 200:
                        return
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(0.2)
        pytest.fail("Disposable workstation server did not become healthy.")

    def stop(self) -> None:
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if self.log:
            self.log.close()


SERVERS = pytest.StashKey[list[WorkstationServer]]()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item):
    """A failed test's report carries the end of each disposable server's log."""
    report = yield
    if report.failed:
        for server in item.stash.get(SERVERS, []):
            log = server.root / "workstation.log"
            if log.exists():
                report.sections.append(
                    (f"workstation server log ({server.url})", log.read_text()[-20000:])
                )
    return report


@pytest.fixture
def workstation_url(tmp_path, request):
    server = WorkstationServer(tmp_path)
    request.node.stash.setdefault(SERVERS, []).append(server)
    try:
        server.start()
        yield server.url
    finally:
        server.stop()


@pytest.fixture(scope="session")
def production_build(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("dist")
    subprocess.run(  # noqa: S603 - fixed Vite entry point writing to a disposable directory
        [
            node_binary(),
            "node_modules/vite/bin/vite.js",
            "build",
            "--outDir",
            str(out),
            "--emptyOutDir",
            "--logLevel",
            "error",
        ],
        cwd=ROOT,
        check=True,
        timeout=300,
    )
    return out


@pytest.fixture
def team_server(tmp_path, production_build, request):
    server = WorkstationServer(tmp_path)
    request.node.stash.setdefault(SERVERS, []).append(server)
    server.env = {
        "RELIABILITY_MODE": "server",
        "RELIABILITY_PUBLIC_ORIGIN": server.url,
        "RELIABILITY_DIST": str(production_build),
    }
    try:
        server.start()
        yield server
    finally:
        server.stop()


@pytest.fixture(autouse=True)
def calculation_timeouts(page):
    # Fits run in Python subprocesses and the first page load compiles the UI.
    page.set_default_timeout(60000)
    expect.set_options(timeout=30000)
