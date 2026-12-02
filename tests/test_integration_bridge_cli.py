"""The bridge's command-line entry point, as the web server calls it."""

import io
import json
import sys

import pytest

import integration_bridge
from integration_tools import evaluate


def run_bridge(monkeypatch, capsys, args=(), payload=None):
    monkeypatch.setattr(sys, "argv", ["integration_bridge", *args])
    raw = (
        b""
        if payload is None
        else payload
        if isinstance(payload, bytes)
        else json.dumps(payload).encode()
    )
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    integration_bridge.main()
    return json.loads(capsys.readouterr().out)


def test_tool_and_life_configuration(monkeypatch, capsys):
    tools = run_bridge(monkeypatch, capsys, ["--tools"])["tools"]
    assert {"system", "planning", "alt", "mission"} <= {tool["id"] for tool in tools}
    life = run_bridge(monkeypatch, capsys, ["--life"])
    assert "Weibull" in life["models"]
    assert life["fit_keys"]


def test_catalog_of_an_empty_folder(monkeypatch, capsys, tmp_path):
    assert run_bridge(monkeypatch, capsys, ["--catalog", str(tmp_path)]) == {"projects": []}


@pytest.mark.parametrize(
    ("payload", "key"),
    [
        ({"action": "dataset_config"}, "columns"),
        ({"action": "model_catalog", "runs": []}, "sources"),
        ({"action": "mission_models", "runs": []}, None),
    ],
)
def test_stdin_actions_dispatch(monkeypatch, capsys, payload, key):
    response = run_bridge(monkeypatch, capsys, payload=payload)
    assert "error" not in response
    if key:
        assert key in response


def test_invalid_requests_report_an_error_and_exit_2(monkeypatch, capsys):
    with pytest.raises(SystemExit) as stopped:
        run_bridge(monkeypatch, capsys, payload={"tool": "not-a-tool"})
    assert stopped.value.code == 2
    assert json.loads(capsys.readouterr().out)["error"]


def test_oversized_requests_are_rejected(monkeypatch, capsys):
    with pytest.raises(SystemExit) as stopped:
        run_bridge(monkeypatch, capsys, payload=b" " * 32_000_001)
    assert stopped.value.code == 2
    assert json.loads(capsys.readouterr().out) == {"error": "Request is too large."}


def test_unknown_tools_are_rejected():
    with pytest.raises(ValueError, match="Unsupported Workstation tool"):
        evaluate({"tool": "not-a-tool"})
