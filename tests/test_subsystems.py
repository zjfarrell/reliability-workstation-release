"""Subsystem blocks: pinned designs inserted structurally, black-box fits, containment."""

from copy import deepcopy

import numpy as np
import pytest
from test_integration_bridge import request as life_request
from test_integration_tools import request as tool_request

from integration_bridge import calculate_life, calculate_tool
from integration_systems import context, diagram

SYSTEMS = [
    {"id": "top", "name": "Spacecraft", "number": "SC-1", "revision": "A"},
    {"id": "loop", "name": "Cooling loop", "number": "CL-2", "revision": "B"},
]


@pytest.fixture(scope="module")
def life():
    return calculate_life(life_request())["run"]


def pump(node_id, life):
    return {
        "id": node_id,
        "kind": "part",
        "part_id": "part-1",
        "name": "Pump " + node_id,
        "reference": {"run_id": life["id"], "model": "Weibull"},
    }


def system_request(life, owner, tree, sources=()):
    req = tool_request("system", life)
    req["owner"] = {"kind": "system", "id": owner, "name": owner}
    req["dependencies"]["tree"] = tree
    req["sources"] = [life, *sources]
    req["systems"] = deepcopy(SYSTEMS)
    req["settings"].update(mission=500, horizon=1500)
    return req


def loop_tree(life):
    """Two 2-of-3 pump groups in series."""

    def group(name):
        return {
            "id": name,
            "kind": "koon",
            "k": 2,
            "name": name,
            "children": [pump(f"{name}{i}", life) for i in range(3)],
        }

    return {
        "id": "root",
        "kind": "series",
        "name": "Cooling loop",
        "children": [group("A"), group("B")],
    }


@pytest.fixture(scope="module")
def loop_run(life):
    return calculate_tool(system_request(life, "loop", loop_tree(life)))["run"]


def block(node_id, run, source="design", model=None):
    reference = {"run_id": run["id"], **({"model": model} if model else {})}
    return {
        "id": node_id,
        "kind": "subsystem",
        "system_id": "loop",
        "name": "Loop " + node_id,
        "source": source,
        "reference": reference,
    }


def flattened(life, prefix):
    """The same loop written out by hand with the IDs insertion must produce."""
    tree = loop_tree(life)
    for node in [tree, *tree["children"], *(c for g in tree["children"] for c in g["children"])]:
        node["id"] = prefix if node is tree else prefix + "/" + node["id"]
    tree["name"] = "Loop " + prefix
    return tree


def result(req):
    return calculate_tool(req)["run"]


def test_nested_design_equals_hand_flattened_tree_including_shared_fit_bounds(life, loop_run):
    parent = {
        "id": "root",
        "kind": "series",
        "name": "Spacecraft",
        "children": [pump("main", life), block("L1", loop_run)],
    }
    flat = {**parent, "children": [pump("main", life), flattened(life, "L1")]}
    nested = result(system_request(life, "top", parent, [loop_run]))
    reference = result(system_request(life, "top", flat))
    assert nested["result"]["reliability"] == pytest.approx(reference["result"]["reliability"])
    for key in ("curves", "quantiles"):
        a, b = nested["result"][key], reference["result"][key]
        assert a["columns"] == b["columns"]
        np.testing.assert_allclose(
            np.array(a["data"], dtype=float), np.array(b["data"], dtype=float), rtol=1e-12
        )
    uncertainty = nested["result"]["uncertainty"]
    assert uncertainty["status"] == "available"
    # Seven pump instances share one fit, so they form one uncertainty group.
    assert len(uncertainty["groups"]) == 1 and len(uncertainty["groups"][0]["node_ids"]) == 7
    group = nested["settings"]["tree"]["children"][1]
    assert group["subsystem"]["system_name"] == "Cooling loop"
    assert group["subsystem"]["run_id"] == loop_run["id"]


def test_lone_subsystem_reproduces_its_own_saved_result(life, loop_run):
    parent = {
        "id": "root",
        "kind": "series",
        "name": "Spacecraft",
        "children": [block("L", loop_run)],
    }
    run = result(system_request(life, "top", parent, [loop_run]))
    assert run["result"]["reliability"] == pytest.approx(loop_run["result"]["reliability"])


def test_two_copies_are_independent_with_distinct_identities(life, loop_run):
    parent = {
        "id": "root",
        "kind": "series",
        "name": "Spacecraft",
        "children": [block("L1", loop_run), block("L2", loop_run)],
    }
    run = result(system_request(life, "top", parent, [loop_run]))
    assert run["result"]["reliability"] == pytest.approx(loop_run["result"]["reliability"] ** 2)
    ids = [n["id"] for n in walk(run["settings"]["tree"])]
    assert len(ids) == len(set(ids))
    assert "L1/A0" in ids and "L2/A0" in ids


def test_black_box_model_equals_a_part_with_the_same_fit(life):
    owned = {**deepcopy(life), "id": "loop-fit", "owner": {"kind": "system", "id": "loop"}}
    box = {
        "id": "root",
        "kind": "series",
        "name": "S",
        "children": [block("L", owned, "model", "Weibull")],
    }
    part = {"id": "root", "kind": "series", "name": "S", "children": [pump("L", life)]}
    nested = result(system_request(life, "top", box, [owned]))
    reference = result(system_request(life, "top", part))
    assert nested["result"]["reliability"] == pytest.approx(reference["result"]["reliability"])
    assert nested["result"]["uncertainty"]["status"] == "available"
    leaf = nested["settings"]["tree"]["children"][0]
    assert leaf["subsystem"]["source"] == "model" and leaf["part_name"] == "Cooling loop"


def test_unpinned_subsystem_blocks_prediction_but_still_draws(life):
    unpinned = {"id": "L", "kind": "subsystem", "system_id": "loop", "name": "Loop"}
    tree = {"id": "root", "kind": "series", "name": "S", "children": [unpinned]}
    req = system_request(life, "top", tree)
    with pytest.raises(ValueError, match="pin a saved design"):
        result(req)
    assert "Loop" in diagram(req)["svg"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"system_id": "missing"}, "Choose a System"),
        ({"project_id": "elsewhere"}, "shared library"),
        ({"source": "curve"}, "saved design or a system-level model"),
        ({"source": "model"}, "Life Data or ALT fit of Cooling loop"),
    ],
)
def test_invalid_subsystem_references_are_rejected(life, loop_run, change, message):
    tree = {
        "id": "root",
        "kind": "series",
        "name": "S",
        "children": [{**block("L", loop_run), **change}],
    }
    with pytest.raises(ValueError, match=message):
        result(system_request(life, "top", tree, [loop_run]))


def test_design_of_another_system_is_rejected(life, loop_run):
    foreign = {**deepcopy(loop_run), "id": "other", "owner": {"kind": "system", "id": "top"}}
    tree = {"id": "root", "kind": "series", "name": "S", "children": [block("L", foreign)]}
    with pytest.raises(ValueError, match="saved System Reliability result of Cooling loop"):
        result(system_request(life, "top", tree, [foreign]))


def test_systems_cannot_contain_themselves(life):
    plain = result(
        system_request(
            life,
            "top",
            {"id": "root", "kind": "series", "name": "S", "children": [pump("p", life)]},
        )
    )
    direct = {
        "id": "root",
        "kind": "series",
        "name": "S",
        "children": [{**block("T", plain), "system_id": "top"}],
    }
    with pytest.raises(ValueError, match="cannot contain itself: Spacecraft › Spacecraft"):
        result(system_request(life, "top", direct, [plain]))
    # Cooling loop pins an older Spacecraft design; Spacecraft then pins that loop.
    loop = result(system_request(life, "loop", direct, [plain]))
    indirect = {"id": "root", "kind": "series", "name": "S", "children": [block("L", loop)]}
    with pytest.raises(ValueError, match="Spacecraft › Cooling loop › Spacecraft"):
        result(system_request(life, "top", indirect, [loop]))


def test_expanded_size_limit_names_subsystem_contents(life):
    big = {
        "id": "root",
        "kind": "parallel",
        "name": "Big",
        "children": [pump(f"p{i}", life) for i in range(79)],
    }
    req = system_request(life, "loop", big)
    req["settings"]["show_ci"] = False
    loop = result(req)
    parent = {
        "id": "root",
        "kind": "series",
        "name": "S",
        "children": [block(f"L{i}", loop) for i in range(7)],
    }
    with pytest.raises(ValueError, match="including subsystem contents"):
        result(system_request(life, "top", parent, [loop]))


def test_allocation_flows_down_to_a_subsystem(life, loop_run):
    req = tool_request("system_allocation", life)
    req["owner"] = {"kind": "system", "id": "top", "name": "Spacecraft", "revision": "A"}
    # Two copies of one System share a requirement, like two instances of one Part.
    req["dependencies"]["tree"]["children"] += [block("L", loop_run), block("M", loop_run)]
    req["sources"].append(loop_run)
    req["systems"] = deepcopy(SYSTEMS)
    loop = next(g for g in context(req)["groups"] if g["kind"] == "subsystem")
    assert loop["system_id"] == "loop" and loop["instances"] == ["Loop L", "Loop M"]
    parent = result(req)
    rows = parent["result"]["comparison"]
    assert [row[rows["columns"].index("Type")] for row in rows["data"]] == ["Part", "Subsystem"]
    target = next(g for g in parent["result"]["groups"] if g["kind"] == "subsystem")
    ref = {"run_id": parent["id"], "group_id": target["id"]}
    mission = parent["result"]["mission"]

    # The loop's own allocation takes the allocated target as its system target.
    sub = tool_request("system_allocation", life)
    sub["owner"] = {"kind": "system", "id": "loop", "name": "Cooling loop", "revision": "B"}
    sub["dependencies"] = {"tree": loop_tree(life), "allocation": ref}
    sub["sources"] = [life, parent]
    sub["settings"].update(
        target=target["reliability"] * 100, mission=mission, confidence=target["confidence"] * 100
    )
    child = result(sub)
    assert child["allocation_requirement"]["system_id"] == "loop"
    assert child["allocation_assessment"]["status"] == "Allocates the allocated target"
    sub["settings"]["target"] = 50.0
    assert result(sub)["allocation_assessment"]["status"].startswith("Allocation inputs differ")

    # The loop's prediction is assessed against it with a one-sided lower bound.
    predicted = system_request(life, "loop", loop_tree(life), [parent])
    predicted["owner"]["revision"] = "B"
    predicted["dependencies"]["allocation"] = ref
    predicted["settings"]["mission"] = mission
    assessment = result(predicted)["allocation_assessment"]
    assert assessment["status"].startswith("Predicted lower bound")
    assert 0 < assessment["lower"] < assessment["point"]
    predicted["settings"]["mission"] = mission / 2
    assert result(predicted)["allocation_assessment"]["status"] == (
        "Evaluated at a different operating life"
    )
    # The requirement belongs to the loop: another System cannot take it.
    predicted["owner"] = {"kind": "system", "id": "top", "name": "Spacecraft", "revision": "A"}
    with pytest.raises(ValueError, match="belonging to this System"):
        result(predicted)


def test_calculated_diagram_matches_saved_nested_result(life, loop_run):
    parent = {"id": "root", "kind": "series", "name": "S", "children": [block("L", loop_run)]}
    req = system_request(life, "top", parent, [loop_run])
    run = result(req)
    drawn = diagram({**req, "run": run})
    assert drawn["has_values"]


def walk(node):
    yield node
    for child in node.get("children", []):
        yield from walk(child)


def test_coupled_combinations_are_no_longer_accepted(life, loop_run):
    tree = {
        "id": "root",
        "kind": "series",
        "name": "S",
        "children": [block("L1", loop_run), block("L2", loop_run)],
        "operating_states": [{"L1": 1, "L2": 1}],
    }
    with pytest.raises(ValueError, match="no longer supported"):
        result(system_request(life, "top", tree, [loop_run]))


def test_newer_source_at_calculation_is_recorded_and_reported(life, loop_run):
    from system_reliability import subsystem_rows

    tree = {"id": "root", "kind": "series", "name": "S", "children": [block("L", loop_run)]}
    req = system_request(life, "top", tree, [loop_run])
    req["subsystem_latest"] = {
        "L": {"run_id": "newer-run", "created_at": "2026-12-01T10:00:00Z", "analysis_name": "Rev C"}
    }
    run = result(req)
    meta = run["settings"]["tree"]["children"][0]["subsystem"]
    assert meta["newer"]["run_id"] == "newer-run"
    rows = subsystem_rows(run["settings"]["tree"])
    assert rows["At calculation"].tolist() == ["Not latest: newer source saved 2026-12-01"]
    assert "Cooling loop" in rows["System"].iloc[0]
    req["subsystem_latest"] = {"L": {"run_id": loop_run["id"]}}
    current = result(req)["settings"]["tree"]
    assert "newer" not in current["children"][0]["subsystem"]
    assert subsystem_rows(current)["At calculation"].tolist() == ["Latest saved source"]
