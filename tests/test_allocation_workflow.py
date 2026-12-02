"""Requirements flow into part work without inventing data or evidence."""

import io
import math
from copy import deepcopy
from typing import Any

import pytest
from pypdf import PdfReader
from scipy.stats import norm
from test_system_allocation import diagram, saved_allocation
from test_system_uncertainty import source

import allocation_workflow as workflow
from organization import create_owned_analysis, empty_project
from planning import calculate_plan, required_units
from projects import fingerprint
from snapshots import pack


def project() -> dict[str, Any]:
    doc = empty_project("Allocation project")
    doc["parts"] = [
        {"id": name, "name": name, "revision": "A", "model": None} for name in ("Motor", "Bearing")
    ]
    return doc


def plan_run(a: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "plan-" + a["id"],
        "analysis_id": a["id"],
        "analysis_name": a["name"],
        "dataset_id": a["dataset_id"],
        "created_at": "2026-10-30T00:00:00Z",
        "workspace": "planning",
        "settings": deepcopy(a["settings"]),
        "view": deepcopy(a["view"]),
        "notes": "",
        "data": [],
        "fingerprint": fingerprint([], a["settings"]),
        "allocation_requirement": deepcopy(a["allocation_requirement"]),
        "result": pack(calculate_plan(a["settings"])),
    }


def created(kind="planning", **changes):
    allocation = saved_allocation(**changes)
    return workflow.create_work(
        project(), allocation, [g["id"] for g in allocation["result"]["groups"]], kind
    ), allocation


@pytest.mark.validation
def test_created_plans_pin_requirements_and_zero_failure_sample_sizes():
    doc, allocation = created()
    assert len(doc["analyses"]) == 2
    for a in doc["analyses"]:
        req = a["allocation_requirement"]
        assert a["part_id"] == req["part_id"]
        assert req["allocation_run_id"] == allocation["id"]
        assert req["confidence"] == pytest.approx(0.95)  # Two groups, three installed units.
        assert req["overall_confidence"] == 0.9
        assert a["settings"]["mission"] == req["mission"]
        assert a["settings"]["unit"] == req["unit"]
        assert a["settings"]["reliability"] == req["reliability"] * 100
        result = calculate_plan(a["settings"])
        expected = math.ceil(math.log1p(-req["confidence"]) / math.log(req["reliability"]))
        assert result.units == expected
        assert req["reliability"] ** result.units <= 1 - req["confidence"]
        assert req["reliability"] ** (result.units - 1) > 1 - req["confidence"]
        assert workflow.assessment(plan_run(a))["status"] == "Plan only · no test outcomes"
    assert all(d["rows"] == [] for d in doc["datasets"])
    old = deepcopy(doc)
    allocation["result"]["settings"]["conditions"] = "Changed"
    allocation["result"]["groups"][0]["reliability"] = 0.5
    assert doc == old


def test_new_life_work_is_empty_and_existing_data_attachment_does_not_refit(monkeypatch):
    doc, allocation = created("life")
    a = doc["analyses"][0]
    group = allocation["result"]["groups"][0]["id"]
    assert a["workspace"] == "life" and a["last_run_id"] is None
    assert a["view"]["mission"] == 1000
    assert all(d["rows"] == [] for d in doc["datasets"])
    existing: dict[str, Any] = create_owned_analysis(doc, "part:Motor", "Measured motor", "life")
    existing["settings"]["unit"] = "days"
    doc["datasets"][-1]["rows"] = [{"Time": 20, "Event": "F"}, {"Time": 30, "Event": "C"}]
    existing["last_run_id"] = "saved-fit"
    before = deepcopy(doc)
    monkeypatch.setattr("analysis.fit_models", lambda *a, **k: pytest.fail("Unexpected fit"))
    out = workflow.attach_analysis(doc, allocation, group, existing["id"])
    attached = out["analyses"][-1]
    assert attached["view"]["mission"] == pytest.approx(1000 / 24)
    assert attached["settings"] == existing["settings"]
    assert attached["last_run_id"] == "saved-fit"
    assert out["datasets"] == before["datasets"] and doc == before
    assert workflow.attach_analysis(out, allocation, group, existing["id"]) == out
    changed = deepcopy(allocation)
    changed["id"] = "new-allocation"
    with pytest.raises(ValueError, match="another allocation"):
        workflow.attach_analysis(out, changed, group, existing["id"])
    with pytest.raises(ValueError, match="owned by this Part"):
        workflow.attach_analysis(doc, allocation, group, doc["analyses"][1]["id"])
    existing["settings"]["unit"] = "cycles"
    with pytest.raises(ValueError, match="unit"):
        workflow.attach_analysis(doc, allocation, group, existing["id"])
    doc["parts"][0]["revision"] = "B"
    with pytest.raises(ValueError, match="revision"):
        workflow.attach_analysis(doc, allocation, group, existing["id"])


def test_handoff_validation_and_atomic_failures():
    doc, allocation = project(), saved_allocation()
    groups = [g["id"] for g in allocation["result"]["groups"]]
    before = deepcopy(doc)
    with pytest.raises(ValueError, match="test plan"):
        workflow.create_work(doc, allocation, groups, "alt")
    for choices in ([], groups * 2):
        with pytest.raises(ValueError, match="different part targets"):
            workflow.create_work(doc, allocation, choices, "life")
    with pytest.raises(ValueError, match="part requirement"):
        workflow.create_work(doc, allocation, ["missing"], "life")
    with pytest.raises(ValueError, match="saved system allocation"):
        workflow.requirement({"result": {}}, groups[0])
    doc["parts"][1]["revision"] = "B"
    with pytest.raises(ValueError, match="revision changed"):
        workflow.create_work(doc, allocation, groups, "planning")
    assert doc["analyses"] == [] and doc["datasets"] == []
    doc = deepcopy(before)
    doc["parts"].pop()
    with pytest.raises(ValueError, match="no project Part"):
        workflow.create_work(doc, allocation, groups, "life")
    assert doc["analyses"] == []
    huge = saved_allocation(target=99.99999999)
    with pytest.raises(ValueError, match="more than"):
        workflow.create_work(before, huge, [g["id"] for g in huge["result"]["groups"]], "planning")
    assert before["analyses"] == []
    out = workflow.create_work(before, allocation, groups, "life")
    out = workflow.create_work(out, allocation, groups, "life")
    assert len({a["name"] for a in out["analyses"]}) == 4


@pytest.mark.validation
def test_completed_test_bound_is_one_sided_at_the_allocated_confidence():
    doc, _ = created()
    a = doc["analyses"][0]
    req = a["allocation_requirement"]
    n = required_units(req["reliability"], req["confidence"], 0)
    a["settings"].update(mode="Evaluate a test", sample_size=n, observed_failures=0)
    assessed = workflow.assessment(plan_run(a))
    assert assessed["lower"] == pytest.approx((1 - req["confidence"]) ** (1 / n))
    assert assessed["status"] == "Test lower bound meets target"
    a["settings"]["sample_size"] = n - 1
    assert workflow.assessment(plan_run(a))["status"] == "Test lower bound below target"
    a["settings"]["observed_failures"] = n - 1
    assert workflow.assessment(plan_run(a))["lower"] == 0


@pytest.mark.parametrize(
    "change",
    [
        {"reliability": 90},
        {"confidence": 90},
        {"mission": 1},
        {"conditions": "Other"},
        {"criterion": "Different"},
    ],
)
def test_modified_plan_inputs_never_satisfy_a_different_requirement(change):
    doc, _ = created()
    a = doc["analyses"][0]
    a["settings"].update(change)
    assert (
        workflow.assessment(plan_run(a))["status"]
        == "Plan inputs differ from allocated requirement"
    )


def life_run():
    src = source()
    allocation = saved_allocation(diagram("Motor"), mission=100, target=85)
    return {
        "id": "measured-run",
        "analysis_id": "measured",
        "analysis_name": "Measured motor",
        "created_at": "2026-10-30T00:00:00Z",
        "dataset_id": src["dataset_id"],
        "data_hash": src["data_hash"],
        "settings": src["settings"],
        "view": {"selected": "Exponential"},
        "result": src["payload"],
        "allocation_requirement": workflow.requirement(
            allocation, allocation["result"]["groups"][0]["id"]
        ),
    }


@pytest.mark.validation
def test_saved_mle_one_sided_lower_bound_against_closed_form_and_units():
    run = life_run()
    assessed = workflow.assessment(run)
    expected = math.exp(-0.001 * 100 * math.exp(norm.ppf(0.9) * 0.0001 / 0.001))
    assert assessed["lower"] == pytest.approx(expected)
    assert assessed["point"] == pytest.approx(math.exp(-0.1))
    assert assessed["status"] == "Model lower bound meets target"
    run["allocation_requirement"]["mission"] /= 24
    run["allocation_requirement"]["unit"] = "days"
    assert workflow.assessment(run)["lower"] == pytest.approx(expected)
    run["allocation_requirement"]["reliability"] = 0.95
    assert workflow.assessment(run)["status"] == "Model lower bound below target"
    run["result"]["fits"]["Exponential"]["method"] = "Least squares"
    assert workflow.assessment(run)["status"] == "Point estimate only · bound unavailable"
    run["allocation_requirement"]["unit"] = "cycles"
    assert workflow.assessment(run)["status"] == "Bound unavailable"
    run["result"]["workspace"] = "repairable"
    run["allocation_requirement"]["unit"] = "hours"
    assert "not assessed" in workflow.assessment(run)["status"]
    assert workflow.assessment({}) == {"status": "No allocated requirement"}


def test_tracker_detects_stale_saved_work_and_retains_allocation_provenance_in_reports():
    from report_builder import report_context
    from reports import build_report

    doc, allocation = created()
    assert all(
        row["Status"] == "Awaiting analysis or test results"
        for row in workflow.linked_work(doc, allocation, [])
    )
    a = doc["analyses"][0]
    run = plan_run(a)
    a["last_run_id"] = run["id"]
    assert (
        workflow.linked_work(doc, allocation, [run])[0]["Status"] == "Plan only · no test outcomes"
    )
    original = deepcopy(run)
    a["settings"]["confidence"] = 90
    assert "Inputs changed" in workflow.linked_work(doc, allocation, [run])[0]["Status"]
    assert run == original
    a["settings"] = deepcopy(run["settings"])
    assert not workflow.requirement_changed(run, a)
    a["allocation_requirement"]["reliability"] = 0.5
    assert workflow.requirement_changed(run, a)
    context = report_context(doc, [run], [run, allocation])[run["id"]]
    assert any(row["Relationship"] == "Allocated requirement" for row in context["trace"])
    missing = report_context(doc, [run], [run])[run["id"]]
    assert any("pinned part requirement is retained" in n for n in missing["notices"])
    html, pdf = build_report("Part demonstration", [run])
    assert b"Allocated requirement" in html and b"Plan only" in html
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "allocation-1" in text and "Part one-sided confidence" in text
