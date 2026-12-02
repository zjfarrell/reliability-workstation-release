"""Independent allocation reference cases and immutable requirement snapshots."""

import io
import itertools
import json
import math
from copy import deepcopy
from typing import Any

import pandas as pd
import pytest
from pypdf import PdfReader
from test_system_uncertainty import source

import system_allocation as allocation
import system_reliability as system
from snapshots import pack, unpack


def diagram(*parts: str, kind="series", k=1) -> dict[str, Any]:
    return {
        "id": "root",
        "name": "Assembly",
        "kind": kind,
        "k": k,
        "children": [
            {
                "id": str(i),
                "name": part + " " + str(i + 1),
                "kind": "part",
                "part_id": part,
                "part_name": part,
                "part_revision": "A",
                "source": None,
            }
            for i, part in enumerate(parts)
        ],
    }


def settings(**changes) -> dict[str, Any]:
    return {**deepcopy(allocation.DEFAULTS), **changes}


def saved_allocation(tree=None, **changes) -> dict[str, Any]:
    configuration = diagram("Motor", "Bearing", "Bearing") if tree is None else tree
    options = settings(**changes)
    return {
        "id": "allocation-1",
        "analysis_id": "system-analysis",
        "analysis_name": "Assembly · reliability allocation",
        "created_at": "2026-10-30T00:00:00Z",
        "workspace": "system",
        "owner": {"kind": "system", "id": "assembly", "name": "Assembly", "revision": "A"},
        "settings": {**options, "tree": configuration},
        "view": {"selected": "Reliability allocation", "plot_view": "Allocated targets"},
        "notes": "",
        "data": [],
        "result": pack(allocation.calculate(configuration, options)),
    }


@pytest.mark.validation
@pytest.mark.parametrize("count", [1, 3, 25])
def test_equal_series_closed_form_and_simultaneous_confidence(count):
    result = allocation.calculate(diagram(*(str(i) for i in range(count))), settings())
    for group in result.groups:
        assert group["reliability"] == pytest.approx(0.95 ** (1 / count), rel=1e-13)
        assert group["confidence"] == pytest.approx(1 - 0.1 / count)
    assert 0.95 <= result.reliability < 0.95 + 1e-13
    assert result.mission == 1000 and result.unit == "hours"


@pytest.mark.validation
def test_weighted_series_accounts_for_multiplicity_and_fixed_targets():
    tree = diagram("Motor", "Bearing", "Bearing", "Controller")
    groups = allocation.groups(tree)
    rules = {
        groups[0]["id"]: {"weight": 2},
        groups[1]["id"]: {"weight": 1},
        groups[2]["id"]: {"fixed": 99.5},
    }
    result = allocation.calculate(tree, settings(method="Weighted", rules=rules))
    expected_scale = -math.log(0.95 / 0.995) / 4
    assert result.scale == pytest.approx(expected_scale)
    assert result.groups[0]["reliability"] == pytest.approx(math.exp(-2 * expected_scale))
    assert result.groups[1]["reliability"] == pytest.approx(math.exp(-expected_scale))
    assert result.groups[2]["reliability"] == 0.995
    assert len(result.groups) == 3
    assert len(result.groups[1]["node_ids"]) == 2
    assert all(g["confidence"] == pytest.approx(1 - 0.1 / 3) for g in result.groups)
    assert result.reliability == pytest.approx(0.95, rel=1e-14)


@pytest.mark.validation
@pytest.mark.parametrize("count", [2, 5, 10])
def test_equal_parallel_closed_form(count):
    result = allocation.calculate(diagram(*(["Fan"] * count), kind="parallel"), settings())
    assert len(result.groups) == 1
    assert result.groups[0]["reliability"] == pytest.approx(1 - 0.05 ** (1 / count))
    assert result.groups[0]["confidence"] == 0.9
    assert result.reliability >= 0.95


@pytest.mark.validation
@pytest.mark.parametrize("k", [1, 2, 3])
def test_weighted_koon_against_independent_state_enumeration(k):
    tree = diagram("A", "B", "C", kind="koon", k=k)
    rules = {g["id"]: {"weight": i + 1} for i, g in enumerate(allocation.groups(tree))}
    result = allocation.calculate(tree, settings(method="Weighted", rules=rules))
    probabilities = [g["reliability"] for g in result.groups]
    expected = sum(
        math.prod(p if success else 1 - p for p, success in zip(probabilities, state, strict=True))
        for state in itertools.product([0, 1], repeat=3)
        if sum(state) >= k
    )
    assert expected == pytest.approx(0.95)
    assert result.reliability == pytest.approx(expected)
    assert probabilities[0] > probabilities[1] > probabilities[2]


def test_nested_logic_grouping_and_unit_invariance():
    tree = diagram("Power", "Fan", "Fan")
    tree["children"] = [
        tree["children"][0],
        {"id": "fans", "name": "Cooling", "kind": "parallel", "children": tree["children"][1:]},
    ]
    hourly = allocation.calculate(tree, settings())
    daily = allocation.calculate(tree, settings(mission=1000 / 24, unit="days"))
    r = hourly.groups[0]["reliability"]
    assert r * (1 - (1 - r) ** 2) == pytest.approx(0.95)
    assert hourly.groups == daily.groups
    assert len(hourly.trail) == 5
    # Revision differences and legacy unowned instances never collapse into one requirement.
    system.find(tree, "2")["part_revision"] = "B"
    assert len(allocation.groups(tree)) == 3
    for leaf in system.walk(tree):
        leaf.pop("part_id", None)
    assert len(allocation.groups(tree)) == 3


@pytest.mark.parametrize("dual", [False, True])
def test_pinned_alt_use_conditions_separate_requirements(dual):
    from alt import ALT_SETTINGS, ALT_VIEW, DUAL_SETTINGS, DUAL_VIEW

    tree = diagram("Fan", "Fan", "Fan")
    src = {
        "kind": "alt",
        "model": "Weibull / Power Exponential" if dual else "Weibull / Exponential",
        "settings": deepcopy(DUAL_SETTINGS if dual else ALT_SETTINGS),
        "view": deepcopy(DUAL_VIEW if dual else ALT_VIEW),
        "unit": "hours",
    }
    for leaf in tree["children"]:
        leaf["source"] = deepcopy(src)
    tree["children"][1]["source"]["view"]["use_stress2" if dual else "use_stress"] += 10
    groups = allocation.calculate(tree, settings()).groups
    assert len(groups) == 2 and len(groups[0]["node_ids"]) == 2
    assert groups[0]["conditions"] != groups[1]["conditions"]
    assert groups[0]["condition_label"] != groups[1]["condition_label"]


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"target": 100}, "System target"),
        ({"target": 0}, "System target"),
        ({"target": float("nan")}, "System target"),
        ({"confidence": 100}, "confidence"),
        ({"confidence": 49}, "confidence"),
        ({"mission": 0}, "Operating life"),
        ({"mission": float("inf")}, "Operating life"),
        ({"unit": "seconds"}, "Choose hours"),
        ({"method": "Unknown"}, "ARINC or FOO"),
        ({"conditions": " "}, "conditions"),
        ({"criterion": ""}, "criterion"),
        ({"rules": {"removed": {}}}, "removed parts"),
    ],
)
def test_invalid_inputs(changes, match):
    with pytest.raises(ValueError, match=match):
        allocation.calculate(diagram("Motor"), settings(**changes))


@pytest.mark.parametrize(
    "rule",
    [
        {"weight": 0},
        {"weight": float("nan")},
        {"fixed": 0},
        {"fixed": 100},
        {"fixed": float("inf")},
    ],
)
def test_invalid_part_rules(rule):
    tree = diagram("Motor")
    group = allocation.groups(tree)[0]["id"]
    with pytest.raises(ValueError, match=r"Weights|Fixed targets"):
        allocation.calculate(tree, settings(method="Weighted", rules={group: rule}))


def test_infeasible_fixed_targets_and_fully_fixed_feasible_case():
    tree = diagram("Motor", "Bearing")
    one, two = [g["id"] for g in allocation.groups(tree)]
    with pytest.raises(ValueError, match="infeasible"):
        allocation.calculate(tree, settings(rules={one: {"fixed": 95}}))
    with pytest.raises(ValueError, match="do not meet"):
        allocation.calculate(tree, settings(rules={one: {"fixed": 95}, two: {"fixed": 95}}))
    fixed = {one: {"fixed": 99}, two: {"fixed": 99}}
    assert allocation.calculate(tree, settings(rules=fixed)).reliability == pytest.approx(0.9801)
    tree["kind"] = "parallel"
    with pytest.raises(ValueError, match="already meet"):
        allocation.calculate(tree, settings(rules={one: {"fixed": 96}}))


def test_unmodeled_installation_preserves_tree_checks_and_rejects_incompatible_units():
    tree = diagram()
    part = {"id": "Motor", "name": "Motor", "revision": "A", "model": None}
    tree = system.install_part(tree, "root", "Motor", [part], allow_unmodeled=True)
    assert allocation.calculate(tree, settings()).groups[0]["reliability"] == pytest.approx(0.95)
    with pytest.raises(ValueError, match="saved part model"):
        system.validate(tree)
    tree["children"][0]["source"] = source()
    with pytest.raises(ValueError, match="unit"):
        allocation.calculate(tree, settings(unit="cycles"))
    tree["children"].append(deepcopy(tree["children"][0]))
    with pytest.raises(ValueError, match="unique identity"):
        allocation.calculate(tree, settings())
    with pytest.raises(ValueError, match="add a part"):
        allocation.calculate(diagram(), settings())
    with pytest.raises(ValueError, match="K must"):
        allocation.calculate(diagram("Fan", kind="koon", k=2), settings())


def test_extreme_weights_do_not_silently_assign_perfect_targets():
    tree = diagram("A", "B", kind="parallel")
    one, two = [g["id"] for g in allocation.groups(tree)]
    with pytest.raises(ValueError, match="numerically"):
        allocation.calculate(
            tree,
            settings(
                target=1, method="Weighted", rules={one: {"weight": 0.001}, two: {"weight": 1000}}
            ),
        )
    result = allocation.calculate(diagram(*(["A"] * 79)), settings(target=99.9999))
    assert result.reliability >= 0.999999 and result.groups[0]["reliability"] < 1


def test_saved_allocation_reopens_and_reports_without_recalculation(monkeypatch):
    from reports import build_report

    run = saved_allocation()
    original = deepcopy(run)
    monkeypatch.setattr(
        allocation, "calculate", lambda *a, **k: pytest.fail("Unexpected allocation")
    )
    result = unpack(json.loads(json.dumps(run["result"], allow_nan=False)))
    assert result.reliability == pytest.approx(0.95)
    assert len(allocation.chart(result).data) == 1
    pd.testing.assert_frame_equal(unpack(pack(result)).comparison, result.comparison)
    html, pdf = build_report("Allocation review", [run], include_data=True)
    assert b"Allocated part targets" in html and b"Bonferroni" in html
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "System target roll-up" in text and "Bearing" in text
    assert run == original


def test_a_standby_group_is_one_element_and_a_deployment_item_a_part():
    tree = diagram("Motor", "Release")
    tree["children"][1]["deployment"] = {"demand": {"kind": "specified", "value": 0.9}}
    pumps = diagram("Pump", "Pump")["children"]
    for i, pump in enumerate(pumps):
        pump["id"] = f"p{i}"
    tree["children"].append(
        {"id": "g", "kind": "standby", "name": "Pumps", "switch": {}, "children": pumps}
    )
    result = allocation.calculate(tree, settings())
    assert [g["kind"] for g in result.groups] == ["part", "part", "standby"]
    assert result.comparison.Type.tolist() == ["Part", "Part", "Standby group"]
    # Three equal series elements: the standby group's spares are its own design.
    for group in result.groups:
        assert group["reliability"] == pytest.approx(0.95 ** (1 / 3), rel=1e-13)
    assert result.groups[2]["instances"] == ["Pumps"]
