"""Browser tests always start their own server with disposable project storage."""

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


class DemoServer:
    def __init__(self, tmp_path, script="app.py"):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            self.port = reservation.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.root = tmp_path
        self.script = script
        self.process = None
        self.log = None

    def start(self):
        env = {
            **os.environ,
            "RELIABILITY_MODE": "local",
            "RELIABILITY_PROJECTS_DIR": str(self.root / "projects"),
            "MPLCONFIGDIR": str(self.root / "matplotlib"),
            "PYTHONPATH": str(ROOT),
        }
        self.log = (self.root / "server.log").open("a")
        self.process = subprocess.Popen(  # noqa: S603 - fixed interpreter and disposable test server
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                self.script,
                "--server.address=127.0.0.1",
                f"--server.port={self.port}",
                "--server.headless=true",
                "--server.fileWatcherType=none",
            ],
            cwd=ROOT,
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                pytest.fail((self.root / "server.log").read_text())
            try:
                with urllib.request.urlopen(self.url + "/_stcore/health", timeout=1) as response:  # noqa: S310 - owned loopback test server
                    if response.status == 200:
                        return
            except (urllib.error.URLError, TimeoutError):
                time.sleep(0.1)
        pytest.fail("Disposable Streamlit server did not become healthy.")

    def stop(self, *, abrupt=False):
        if self.process:
            self.process.kill() if abrupt else self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if self.log:
            self.log.close()


@pytest.fixture
def app_url(tmp_path):
    server = DemoServer(tmp_path)
    try:
        server.start()
        yield server.url
    finally:
        server.stop()


@pytest.fixture
def analysis_server(tmp_path):
    server = DemoServer(tmp_path, "tests/browser/slow_fit_app.py")
    try:
        server.start()
        yield server
    finally:
        server.stop()


@pytest.fixture(autouse=True)
def browser_timeouts(page):
    page.set_default_timeout(30000)


# Any change to the app's run state after the watch starts means a run began; it has finished once it is back
# to notRunning. Checking notRunning alone can pass before the action's own run has started.
WATCH_RUN = """() => {
  const app = document.querySelector('[data-testid="stApp"]');
  window.__streamlitRan = false;
  window.__streamlitWatch?.disconnect();
  window.__streamlitWatch = new MutationObserver(() => { window.__streamlitRan = true; });
  window.__streamlitWatch.observe(app, {attributes: true, attributeFilter: ['data-test-script-state']});
}"""
RUN_FINISHED = """() => window.__streamlitRan
  && document.querySelector('[data-testid="stApp"]').getAttribute('data-test-script-state') === 'notRunning'"""


@pytest.fixture
def streamlit_run(page):
    """Wait, after the block, for the Streamlit run that the block's action started to finish."""

    @contextmanager
    def finished(timeout=30000):
        page.evaluate(WATCH_RUN)
        yield
        page.wait_for_function(RUN_FINISHED, timeout=timeout)

    return finished
