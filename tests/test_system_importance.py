"""Importance measures and minimal cut sets against closed forms and brute force."""

import itertools
from typing import Any

import numpy as np
import pandas as pd
import pytest
from test_system_mission import _random_design, fits, moded, part, phase, run, sf, weibull

import system_reliability as s
from system_importance import MAX_CUT_SETS, cut_sets, element_labels

__all__ = ["fits", "weibull"]  # fixtures shared with the mission tests


def constant(tree, **view):
    return s.calculate({**s.SETTINGS, "tree": tree}, {**s.VIEW, **view})


def by_element(result):
    return result.importance.set_index("Element ID")


def test_series_parallel_importance_and_cut_sets_match_closed_form(weibull):
    tree = {
        "id": "root",
        "kind": "series",
        "name": "System",
        "children": [
            part("a", weibull),
            {
                "id": "pair",
                "kind": "parallel",
                "name": "Pair",
                "children": [part("b", weibull), part("c", weibull)],
            },
        ],
    }
    result = constant(tree, mission=500.0)
    r = sf(weibull, 500)
    system = r * (1 - (1 - r) ** 2)
    assert result.reliability == pytest.approx(system, rel=1e-10)
    rows = by_element(result)
    assert rows.loc["a", "Birnbaum"] == pytest.approx(1 - (1 - r) ** 2, rel=1e-10)
    assert rows.loc["b", "Birnbaum"] == pytest.approx(r * (1 - r), rel=1e-10)
    assert rows.loc["a", "Criticality"] == pytest.approx(
        (1 - (1 - r) ** 2) * (1 - r) / (1 - system), rel=1e-10
    )
    assert rows.loc["a", "Improvement potential"] == pytest.approx(
        1 - (1 - r) ** 2 - system, rel=1e-10
    )
    assert rows.loc["a", "Rank"] == 1
    assert rows.loc["a", "Element reliability"] == pytest.approx(r, rel=1e-10)
    cuts = result.cut_sets
    assert cuts.Elements.tolist() == ["Unit a", "Unit b + Unit c"]
    assert cuts.Probability.tolist() == pytest.approx([1 - r, (1 - r) ** 2], rel=1e-10)
    assert result.cut_set_summary == {
        "order": 6,
        "complete": True,
        "count": 2,
        "single_points": 1,
    }
    # Importance over time agrees with the value at the operating life.
    curve = result.importance_curves
    a = curve[curve.Element == "Unit a"].set_index("Time").Birnbaum
    assert a[500.0] == pytest.approx(rows.loc["a", "Birnbaum"], rel=1e-10)
    assert set(curve.Element) == {"Unit a", "Unit b", "Unit c"}


def test_saved_results_keep_importance_and_chart_it(weibull):
    tree = {"id": "root", "kind": "series", "name": "System", "children": [part("a", weibull)]}
    result = constant(tree)
    back = s.unpack_result(s.pack_result(result))
    pd.testing.assert_frame_equal(back.importance, result.importance, check_dtype=False)
    pd.testing.assert_frame_equal(back.cut_sets, result.cut_sets, check_dtype=False)
    assert back.cut_set_summary["single_points"] == 1
    figure = s.chart(back, "Importance over time")
    assert [trace["name"] for trace in figure.to_dict()["data"]] == ["Unit a"]
    titles = [
        title
        for title, _ in s.report_sections({"result": s.pack_result(result), "view": s.VIEW})[2]
    ]
    assert {"Importance", "Minimal cut sets"} <= set(titles)
    # Results saved before importance existed still unpack, and say what to do.
    legacy = s.pack_result(result)
    for key in ["importance", "importance_curves", "cut_sets", "cut_set_summary"]:
        legacy.pop(key)
    with pytest.raises(ValueError, match="again"):
        s.chart(s.unpack_result(legacy), "Importance over time")


def test_k_of_n_and_off_elements_give_their_cut_sets():
    three = {
        "id": "g",
        "kind": "koon",
        "k": 2,
        "name": "Two of three",
        "children": [{"id": x, "kind": "part", "name": x.upper()} for x in "xyz"],
    }
    sets, _cap, complete = cut_sets(three)
    assert sorted(sorted(c) for c in sets) == [["x", "y"], ["x", "z"], ["y", "z"]]
    assert complete
    off = {**three, "children": [{**three["children"][0], "off": True}, *three["children"][1:]]}
    sets, _, _ = cut_sets(off)
    assert sorted(sorted(c) for c in sets) == [["y"], ["z"]]
    never = {**three, "required": False}
    assert cut_sets(never)[0] == []
    series = {"id": "r", "kind": "series", "name": "R", "children": [{**off["children"][0]}]}
    assert cut_sets(series)[0] == [frozenset()]


def _fails(tree, failed):
    leaves = {
        n["id"]: (lambda t, w=float(n["id"] not in failed): (np.array([w]), np.array([0.0])))
        for n in s.walk(tree)
        if n["kind"] == "part"
    }
    return s.evaluate(tree, np.array([0.0]), leaves)[0][0] < 0.5


@pytest.mark.parametrize("seed", range(8))
def test_cut_sets_match_brute_force(seed):
    rng = np.random.default_rng(seed)
    tree: dict[str, Any] = _random_design(rng, 7)
    for group in tree["children"]:
        n = len(group["children"])
        group.update(kind="koon", k=int(rng.integers(1, n + 1)))
    if seed % 2:
        tree.update(kind="koon", k=max(1, len(tree["children"]) - 1))
    ids = [n["id"] for n in s.walk(tree) if n["kind"] == "part"]
    failing = [
        frozenset(c)
        for size in range(len(ids) + 1)
        for c in itertools.combinations(ids, size)
        if _fails(tree, set(c))
    ]
    minimal = {c for c in failing if not any(o < c for o in failing)}
    sets, cap, complete = cut_sets(tree)
    assert complete and set(sets) == {c for c in minimal if len(c) <= cap}


def test_too_many_cut_sets_lowers_the_order_shown():
    rows = [
        {
            "id": f"s{i}",
            "kind": "series",
            "name": f"S{i}",
            "children": [{"id": f"p{i}_{j}", "kind": "part", "name": "P"} for j in range(40)],
        }
        for i in range(2)
    ]
    tree = {"id": "root", "kind": "parallel", "name": "Root", "children": rows}
    sets, cap, complete = cut_sets(tree)
    # 1,600 pairs do not fit; there is no single-point failure.
    assert 40 * 40 > MAX_CUT_SETS
    assert (sets, cap, complete) == ([], 1, False)
    labels = element_labels(tree)
    assert labels["p0_0"] == "P 1" and len(set(labels.values())) == 80


def test_phased_importance_and_cut_sets_follow_each_phase(weibull):
    """Launch needs both units; cruise needs either."""
    pair = {
        "id": "pair",
        "kind": "parallel",
        "name": "Pair",
        "children": [part("a", weibull), part("b", weibull)],
    }
    tree = moded(pair, launch=({}, {"pair": {"k": 2}}))
    result = run(tree, [phase("Launch", 100, mode="launch"), phase("Cruise", 400)])
    r1, r2 = sf(weibull, 100), sf(weibull, 500)
    rows = by_element(result)
    # With A perfect the mission needs B through launch; with A failed launch fails.
    assert rows.loc["a", "Birnbaum"] == pytest.approx(r1, rel=1e-10)
    assert rows.loc["a", "Improvement potential"] == pytest.approx(
        r1 - result.reliability, rel=1e-10
    )
    assert rows.loc["a", "Element reliability"] == pytest.approx(r2, rel=1e-10)
    cuts = result.cut_sets
    assert cuts[["Phase", "Elements"]].values.tolist() == [
        ["Launch", "Unit a"],
        ["Launch", "Unit b"],
        ["Cruise", "Unit a + Unit b"],
    ]
    assert cuts.Probability.tolist() == pytest.approx([1 - r1, 1 - r1, (1 - r2) ** 2], rel=1e-10)
    assert result.cut_set_summary["single_points"] == 2
    # Phases with the same requirements share one list, at the end of the last of them.
    joined = run(
        tree,
        [phase("Launch", 100, mode="launch"), phase("Cruise", 200), phase("Coast", 200)],
    )
    assert joined.cut_sets.Phase.tolist()[-1] == "Cruise, Coast"
    assert joined.cut_sets.Probability.tolist()[-1] == pytest.approx((1 - r2) ** 2, rel=1e-10)
    curve = result.importance_curves
    assert curve[curve.Element == "Unit a"].Birnbaum.iloc[-1] == pytest.approx(r1, rel=1e-10)
    # A single-point failure in two phases is one element.
    landing = run(
        tree,
        [
            phase("Launch", 100, mode="launch"),
            phase("Cruise", 200),
            phase("Landing", 1, mode="launch"),
        ],
    )
    assert (landing.cut_sets.Order == 1).sum() == 4
    assert landing.cut_set_summary["single_points"] == 2
