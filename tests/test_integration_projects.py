"""Imported observations and immutable snapshots remain usable without refitting."""

import hashlib
from pathlib import Path

import pytest

from integration_datasets import configuration, operation
from integration_plots import saved_plot
from integration_projects import import_project


@pytest.fixture(scope="module")
def imported():
    root = Path(__file__).resolve().parents[1] / "projects"
    source = root / "735740904903463b9b0a175b86fc0a93" / "project.sqlite3"
    if not source.exists():
        pytest.skip("Local Streamlit example is not present")
    before = hashlib.sha256(source.read_bytes()).digest()
    result = import_project(root, source.parent.name)
    assert hashlib.sha256(source.read_bytes()).digest() == before
    return result


def test_every_imported_frozen_snapshot_renders(imported, monkeypatch):
    import fitting

    def forbidden(*args, **kwargs):
        raise AssertionError("Opening a saved result must not refit")

    # Original chart code reconstructs saved distributions, never the fitter.
    monkeypatch.setattr(fitting, "fit_models", forbidden, raising=False)
    for run in imported["runs"]:
        assert saved_plot(run)["plot"]["data"], run["id"]


def test_imported_assets_and_dependencies_are_resolved(imported):
    project, runs = imported["project"], imported["runs"]
    identities = {r["id"] for r in runs}
    assert project["datasets"] and project["analyses"]
    assert any(d["rows"] for d in project["datasets"])
    for a in project["analyses"]:
        if a["workspace"] == "system":
            assert a["dependencies"]["tree"]
    for r in runs:
        if r["workspace"] == "system_comparison":
            assert set(r["dependencies"]["designs"]) <= identities
            assert r["settings"]["baseline"] in r["dependencies"]["designs"]


def test_dataset_conversion_preserves_censoring_counts_and_caller():
    asset = {
        "id": "data",
        "workspace": "alt",
        "name": "Calibration",
        "metadata": configuration()["defaults"]["alt"],
        "rows": [{"Time": 48, "Status": "Censored", "Count": 3, "Stress": 25}],
    }
    metadata = {**asset["metadata"], "unit": "days", "stress_unit": "°F"}
    result = operation({"asset": asset, "metadata": metadata, "operation": "convert"})
    row = result["asset"]["rows"][0]
    assert row == {"Time": 2, "Status": "Censored", "Count": 3, "Stress": 77}
    assert asset["rows"][0]["Time"] == 48
    assert result["asset"]["unit_changes"]


def test_dataset_label_correction_does_not_convert_observations():
    asset = {
        "id": "data",
        "workspace": "life",
        "name": "Data",
        "metadata": {"unit": "hours"},
        "rows": [{"Time": 48, "Status": "Failed", "Count": 1}],
    }
    result = operation({"asset": asset, "metadata": {"unit": "days"}})
    assert result["asset"]["rows"] == asset["rows"]
    with pytest.raises(ValueError, match="calendar"):
        operation({"asset": asset, "metadata": {"unit": "cycles"}, "operation": "convert"})


def test_loading_converted_version_preserves_physical_controls_and_saved_rows():
    before = configuration()["defaults"]["alt_dual"]
    after = {**before, "unit": "days", "stress_unit": "°F"}
    asset = {
        "id": "data",
        "name": "Tests",
        "workspace": "alt_dual",
        "metadata": after,
        "rows": [{"Time": 2, "Stress": 77}],
    }
    inputs = {
        **before,
        "mission": 48,
        "normal_sigma": 24,
        "target_mtbf": "",
        "use_stress": 25,
        "use_stress2": 50,
    }
    result = operation(
        {"asset": asset, "metadata": after, "inputs": inputs, "operation": "convert_controls"}
    )["inputs"]
    assert result["mission"] == 2
    assert result["normal_sigma"] == 1
    assert result["use_stress"] == pytest.approx(77)
    assert result["use_stress2"] == 50
    assert result["target_mtbf"] == ""
    assert "gof_request" not in result
    assert asset["rows"] == [{"Time": 2, "Stress": 77}]
    assert inputs["mission"] == 48


def test_streamlit_zip_import_is_an_independent_copy(tmp_path):
    from integration_projects import import_archive
    from organization import empty_project
    from projects import ProjectStore

    original = ProjectStore(tmp_path / "source")
    doc = empty_project("Portable project")
    original.save(doc, expected_version=0)
    archive = tmp_path / "project.zip"
    archive.write_bytes(original.export())
    result = import_archive(archive)
    assert result["project"]["name"] == "Portable project"
    assert result["project"]["id"] != doc["id"]
    assert original.load()[0]["id"] == doc["id"]
