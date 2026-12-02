"""Numerical parity, frozen evidence and read-only legacy project discovery."""

import hashlib
import json
from copy import deepcopy

import pytest

from analysis import fit_models
from integration_bridge import calculate_life, catalog
from life_data import rows_frame
from model_library import reference
from organization import empty_project
from projects import ProjectStore
from snapshots import pack, unpack


def request():
    return {
        "schema": 1,
        "request_id": "request-1",
        "project_id": "project-1",
        "analysis_id": "analysis-1",
        "dataset_id": "dataset-1",
        "input_revision": 3,
        "owner": {"kind": "part", "id": "part-1", "name": "Test part"},
        "rows": [
            *[
                {"Time": t, "Status": "Failed", "Count": 1}
                for t in [54, 187, 216, 240, 244, 335, 361, 373, 375, 386]
            ],
            {"Time": 500, "Status": "Censored", "Count": 10},
        ],
        "settings": {"models": ["Weibull"], "confidence": 0.95, "unit": "Hours"},
        "engineering_evidence": {"origin": "Synthetic", "failure_criterion": "Reference case"},
    }


@pytest.mark.parametrize("model", ["Weibull", "Lognormal", "Exponential"])
def test_bridge_matches_existing_numerical_and_snapshot_path(model):
    value = request()
    value["settings"]["models"] = [model]
    original = deepcopy(value)
    run = calculate_life(value)["run"]
    expected = pack(fit_models(rows_frame(value["rows"]), [model], confidence=0.95))
    actual = deepcopy(run["result"])
    actual.pop("build_provenance")
    expected.pop("build_provenance")
    assert actual == expected
    assert value == original
    assert run["owner"] == value["owner"]
    assert run["settings"]["unit"] == "hours"
    assert run["settings"]["confidence"] == 95
    assert run["result"]["build_provenance"]["packages"]["reliability"] == "0.9.0"
    assert reference(run, model)["run_id"] == run["id"]
    assert pack(unpack(run["result"])) == run["result"]
    json.dumps(run, allow_nan=False)


@pytest.mark.parametrize(
    "key,value",
    [
        ("schema", 2),
        ("request_id", ""),
        ("project_id", None),
        ("input_revision", -1),
        ("input_revision", True),
        ("owner", {"kind": "dataset", "id": "x"}),
        ("owner", {"kind": "part"}),
        ("rows", []),
        ("rows", [None]),
        ("settings", {"unknown": 1}),
        ("settings", {"models": []}),
        ("settings", {"confidence": True}),
        ("settings", {"confidence": 1}),
        ("settings", {"unit": "Kelvin"}),
        ("settings", {"models": ["Unsupported"]}),
        ("engineering_evidence", {"origin": "Invented"}),
        ("engineering_evidence", {"origin": "Synthetic", "failure_criterion": "x" * 2001}),
    ],
)
def test_bridge_rejects_invalid_requests(key, value):
    payload = request()
    payload[key] = value
    with pytest.raises(ValueError):
        calculate_life(payload)


def test_catalog_retains_existing_identities_without_writing_database(tmp_path):
    doc = empty_project("Existing project")
    doc["parts"] = [
        {"id": "part-original", "name": "Pump", "number": "P-1", "model": {"large": "payload"}}
    ]
    directory = tmp_path / doc["id"]
    store = ProjectStore(directory)
    store.save(doc, 0)
    path = directory / "project.sqlite3"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    records = catalog(tmp_path)
    assert records[0]["id"] == doc["id"]
    parts = records[0]["parts"]
    assert isinstance(parts, list)
    assert parts[0]["id"] == "part-original"
    assert "model" not in parts[0]
    assert records[0]["read_only"] is True
    assert records[0]["saved_runs"] == 0
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_catalog_skips_linked_directories_and_missing_projects(tmp_path):
    target = tmp_path / "outside"
    target.mkdir()
    (tmp_path / "alias").symlink_to(target, target_is_directory=True)
    assert catalog(tmp_path) == []


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("null", "Send a JSON object."),
        ("[]", "Send a JSON object."),
        ('{"action": "mission_models"}', "The request is missing runs."),
        ('{"schema": 1, "tool": "system", "settings": true}', "settings must be an object."),
        ('{"schema": 1, "dependencies": []}', "dependencies must be an object."),
    ],
)
def test_bridge_reports_malformed_requests_as_input_errors(monkeypatch, capsys, raw, message):
    import io
    import sys

    import integration_bridge

    monkeypatch.setattr(sys, "argv", ["integration_bridge.py"])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw.encode())))
    with pytest.raises(SystemExit) as exit_:
        integration_bridge.main()
    assert exit_.value.code == 2
    assert json.loads(capsys.readouterr().out) == {"error": message}
