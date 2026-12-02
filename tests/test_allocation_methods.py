"""Handbook examples plus independent checks of architecture extensions."""

import io
import json
import math
from copy import deepcopy

import pandas as pd
import pytest
from pypdf import PdfReader
from test_app import by_label
from test_system_allocation import diagram, saved_allocation, settings
from test_system_reliability import prepared_app

import system_allocation as allocation
from allocation_methods import GRADES, comparable_settings, input_rows
from projects import ProjectStore, fingerprint
from snapshots import pack, unpack

PARTS = ["Power", "Telemetry", "Propulsion", "Orbit control", "Structure", "Payload"]


def rules_for(tree, entries):
    return {g["id"]: rule for g, rule in zip(allocation.groups(tree), entries, strict=True)}


@pytest.mark.validation
def test_arinc_matches_handbook_table_1_5_11_without_linear_probability_approximation():
    tree = diagram(*PARTS)
    shares = [0.15, 0.20, 0.10, 0.15, 0.10, 0.30]
    # Historical marginal failure probabilities approximate a 10% series total.
    rules = rules_for(tree, [{"historical_failure": s * 10} for s in shares])
    result = allocation.calculate(tree, settings(method="ARINC", target=90, rules=rules))
    for g, w in zip(result.groups, shares, strict=True):
        assert g["normalized_weight"] == pytest.approx(w)
        assert g["reliability"] == pytest.approx(0.9**w, rel=1e-13)
    assert result.groups[0]["reliability"] == pytest.approx(0.9843, abs=0.00005)
    assert result.reliability >= 0.9
    assert result.method_detail["scope"] == "Series allocation"
    assert "approximation" in " ".join(result.notices)
    # Scaling all historical probabilities equally leaves the apportionment unchanged.
    smaller = rules_for(tree, [{"historical_failure": s} for s in shares])
    other = allocation.calculate(tree, settings(method="ARINC", target=90, rules=smaller))
    assert [g["reliability"] for g in other.groups] == pytest.approx(
        [g["reliability"] for g in result.groups]
    )


@pytest.mark.validation
def test_foo_matches_handbook_table_1_5_12_using_products_not_sums():
    tree = diagram(*PARTS)
    ratings = [(6, 5, 5, 5), (6, 4, 7, 6), (5, 6, 5, 5), (8, 8, 5, 7), (4, 2, 10, 8), (7, 6, 7, 2)]
    rules = rules_for(tree, [dict(zip(GRADES, row, strict=True)) for row in ratings])
    result = allocation.calculate(tree, settings(method="FOO", target=90, rules=rules))
    products = [750, 1008, 750, 2240, 640, 588]
    assert sum(products) == 5976
    for g, product in zip(result.groups, products, strict=True):
        assert g["weight"] == product
        assert g["normalized_weight"] == pytest.approx(product / 5976)
        assert g["reliability"] == pytest.approx(0.9 ** (product / 5976), rel=1e-13)
    assert result.groups[3]["reliability"] == pytest.approx(0.96128, abs=0.000005)
    assert result.method_inputs["Grade product"].tolist() == products
    assert result.reliability == pytest.approx(0.9)


@pytest.mark.validation
@pytest.mark.parametrize("method", ["Equal", "ARINC", "FOO"])
def test_repeated_parts_fixed_constraints_and_normalized_instance_weights(method):
    tree = diagram("A", "B", "B", "Fixed")
    entries = [
        {
            "historical_failure": 2,
            "complexity": 2,
            "technology": 1,
            "operating_time": 1,
            "environment": 1,
        },
        {"historical_failure": 1, **dict.fromkeys(GRADES, 1)},
        {"fixed": 99.5},
    ]
    result = allocation.calculate(tree, settings(method=method, rules=rules_for(tree, entries)))
    first_weight = 1 / 3 if method == "Equal" else 2 / 4
    second_weight = 1 / 3 if method == "Equal" else 1 / 4
    assert result.groups[0]["reliability"] == pytest.approx((0.95 / 0.995) ** first_weight)
    assert result.groups[1]["reliability"] == pytest.approx((0.95 / 0.995) ** second_weight)
    assert result.groups[2]["reliability"] == 0.995
    assert result.groups[2]["normalized_weight"] is None
    assert sum(
        g["normalized_weight"] * len(g["node_ids"]) for g in result.groups[:2]
    ) == pytest.approx(1)
    assert result.method_detail["fixed_targets"]
    assert "constrained extension" in " ".join(result.notices)


@pytest.mark.parametrize("method", ["ARINC", "FOO"])
def test_parallel_extension_preserves_score_ratios_and_exact_system_target(method):
    tree = diagram("A", "B", kind="parallel")
    rules = rules_for(
        tree,
        [
            {"historical_failure": 1, **dict.fromkeys(GRADES, 1)},
            {
                "historical_failure": 2,
                "complexity": 2,
                "technology": 1,
                "operating_time": 1,
                "environment": 1,
            },
        ],
    )
    result = allocation.calculate(tree, settings(method=method, rules=rules))
    a, b = [g["reliability"] for g in result.groups]
    assert math.log(b) / math.log(a) == pytest.approx(2)
    assert 1 - (1 - a) * (1 - b) == pytest.approx(0.95)
    assert result.method_detail["scope"] == "Architecture-adjusted extension"
    assert "handbook formulas apply to series" in " ".join(result.notices)
    assert result.groups[0]["confidence"] == pytest.approx(0.95)


@pytest.mark.parametrize("value", [None, 0, -1, 101, float("nan"), float("inf"), True, "1"])
def test_arinc_requires_explicit_positive_comparable_history(value):
    tree = diagram("Motor")
    with pytest.raises(ValueError, match="positive historical"):
        allocation.calculate(
            tree, settings(method="ARINC", rules=rules_for(tree, [{"historical_failure": value}]))
        )


@pytest.mark.parametrize("field", list(GRADES))
@pytest.mark.parametrize("value", [None, 0, 11, 1.5, float("inf"), True])
def test_foo_requires_each_integer_rating(field, value):
    tree = diagram("Motor")
    rules = rules_for(tree, [{**dict.fromkeys(GRADES, 1), field: value}])
    with pytest.raises(ValueError, match="whole number from 1 to 10"):
        allocation.calculate(tree, settings(method="FOO", rules=rules))


def test_historical_and_foo_inputs_are_preserved_in_reports_and_snapshots(monkeypatch):
    from reports import build_report

    tree = diagram("A", "B")
    entries = [
        {"complexity": 2, "technology": 3, "operating_time": 4, "environment": 5},
        dict.fromkeys(GRADES, 1),
    ]
    run = saved_allocation(
        tree, method="FOO", rules=rules_for(tree, entries), basis="Design review A"
    )
    saved = json.loads(json.dumps(run, allow_nan=False))
    monkeypatch.setattr(
        allocation, "calculate", lambda *a, **k: pytest.fail("Unexpected allocation")
    )
    restored = unpack(saved["result"])
    pd.testing.assert_frame_equal(restored.method_inputs, unpack(pack(restored)).method_inputs)
    html, pdf = build_report("FOO review", [saved])
    assert b"Allocation method inputs" in html and b"Design review A" in html
    text = " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())
    assert "Technology maturity" in text and "Grade product" in text
    assert "Series allocation" in text
    # Older Equal/Weighted snapshots have no new fields and keep their saved numbers and notes.
    legacy = deepcopy(saved["result"])
    legacy.pop("method_inputs")
    legacy.pop("method_detail")
    legacy["settings"]["method"] = "Weighted"
    legacy["notices"] = ["Original custom rule"]
    assert unpack(legacy).settings["method"] == "Weighted"
    assert pack(unpack(legacy))["notices"] == ["Original custom rule"]
    assert input_rows([], {}, "Equal") == []


def test_ui_foo_requires_ratings_preserves_switching_and_hands_off_targets():
    app = prepared_app()
    by_label(app.button, "Add instance").click().run()
    select = by_label(app.selectbox, "Allocation method")
    assert select.options == [
        "Equal allocation",
        "Proportional allocation (ARINC)",
        "Feasibility-of-objectives (FOO)",
    ]
    select.set_value("FOO").run()
    by_label(app.button, "Allocate part targets").click().run()
    assert any("rate complexity" in e.value for e in app.error)
    a = app.session_state.project_doc["analyses"][-1]
    key = (
        "allocation_"
        + a["id"]
        + "_"
        + fingerprint([], {"tree": a["settings"]["tree"], "method": "FOO"})
    )
    app.session_state[key] = {
        "edited_rows": {0: {label: 5 for label, _ in GRADES.values()}},
        "added_rows": [],
        "deleted_rows": [],
    }
    by_label(app.text_input, "Allocation basis / reference").set_value("Design review")
    by_label(app.button, "Allocate part targets").click().run()
    assert not app.exception and not app.error
    a = app.session_state.project_doc["analyses"][-1]
    saved = ProjectStore(app.session_state.project_path).get_run(a["allocation_run_id"])
    assert saved["result"]["method_detail"]["name"] == "Feasibility-of-objectives (FOO)"
    assert saved["result"]["groups"][0]["weight"] == 625
    by_label(app.selectbox, "Allocation method").set_value("ARINC").run()
    by_label(app.button, "Allocate part targets").click().run()
    assert any("positive historical" in e.value for e in app.error)
    by_label(app.selectbox, "Allocation method").set_value("FOO").run()
    assert not by_label(app.button, "Create part test plan").disabled
    by_label(app.button, "Create part test plan").click().run()
    assert not app.exception and not app.error
    req = app.session_state.project_doc["analyses"][-1]["allocation_requirement"]
    assert req["allocation_run_id"] == saved["id"]
    assert req["allocation_method"]["name"] == "Feasibility-of-objectives (FOO)"
    assert req["reliability"] == pytest.approx(0.95)


def test_inactive_method_values_do_not_invalidate_saved_targets():
    before = settings(method="FOO", rules={"part": {**dict.fromkeys(GRADES, 5), "fixed": None}})
    after = deepcopy(before)
    after["rules"]["part"]["historical_failure"] = None
    assert comparable_settings(after) == comparable_settings(before)
    after["rules"]["part"]["complexity"] = 6
    assert comparable_settings(after) != comparable_settings(before)


def test_legacy_custom_weights_require_explicit_new_method_selection():
    from test_app import analysis_app

    app = prepared_app()
    by_label(app.button, "Add instance").click().run()
    path = app.session_state.project_path
    store = ProjectStore(path)
    doc, version, _ = store.load()
    a = doc["analyses"][-1]
    a["allocation_draft"] = settings(method="Weighted")
    # Save an older draft using the same optimistic-write contract as the application.
    store.save(doc, expected_version=version)
    reopened = analysis_app(timeout=60)
    assert not reopened.exception
    assert by_label(reopened.selectbox, "Allocation method").value is None
    assert by_label(reopened.button, "Allocate part targets").disabled
    assert any("saved custom-weight allocation" in c.value for c in reopened.caption)
    by_label(reopened.selectbox, "Allocation method").set_value("Equal").run()
    by_label(reopened.button, "Allocate part targets").click().run()
    assert not reopened.exception and not reopened.error
