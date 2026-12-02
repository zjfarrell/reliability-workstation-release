"""Standby groups, deployment items and demand reliabilities against closed forms."""

import math

import numpy as np
import pytest
from test_system_mission import exponential, fits, moded, part, phase, run, sf, weibull

import system_reliability as s
from system_standby import validate_demand

__all__ = ["exponential", "fits", "weibull"]  # fixtures shared with the mission tests

PERFECT = {"kind": "specified", "value": 1.0, "basis": "Ideal switch"}


def rate(source):
    return float(s.distribution(source).Lambda)


def unit(node_id, source, **models):
    states = {state: {"estimate": value} for state, value in models.items()}
    return part(node_id, source, **({"state_models": states} if states else {}))


def standby(members, switch=PERFECT, node_id="g"):
    return {
        "id": node_id,
        "kind": "standby",
        "name": "Pumps",
        "switch": switch,
        "children": members,
    }


def root(*children):
    return {"id": "root", "kind": "series", "name": "System", "children": list(children)}


def constant(tree, mission=500.0):
    return s.calculate(
        {**s.SETTINGS, "tree": tree}, {**s.VIEW, "mission": mission, "horizon": 1500.0}
    )


def test_cold_standby_of_identical_exponential_units(exponential):
    lam = rate(exponential)
    tree = moded(
        root(standby([unit("a", exponential), unit("b", exponential, cold=0.0)])),
        nominal={"b": "cold"},
    )
    result = constant(tree)
    t = 500.0
    assert result.reliability == pytest.approx(math.exp(-lam * t) * (1 + lam * t), rel=1e-6)
    curve = result.curves.set_index("Time").R
    assert curve[1500.0] == pytest.approx(math.exp(-lam * 1500) * (1 + lam * 1500), rel=1e-5)
    assert result.standby_errors["g"] < 1e-4
    assert any("quadrature error estimate" in note for note in result.notices)
    # A three-unit cold group: one more term of the Poisson series.
    three = moded(
        root(
            standby(
                [
                    unit("a", exponential),
                    unit("b", exponential, cold=0.0),
                    unit("c", exponential, cold=0.0),
                ]
            )
        ),
        nominal={"b": "cold", "c": "cold"},
    )
    x = lam * t
    assert constant(three).reliability == pytest.approx(
        math.exp(-x) * (1 + x + x * x / 2), rel=1e-5
    )


def test_switching_and_warm_waiting_match_the_closed_form(exponential):
    lam, p, m = rate(exponential), 0.9, 0.3
    switch = {"kind": "specified", "value": p, "basis": "Vendor data"}
    tree = moded(
        root(standby([unit("a", exponential), unit("b", exponential, warm=m)], switch)),
        nominal={"b": "warm"},
    )
    t, mu = 500.0, m * lam
    exact = math.exp(-lam * t) * (1 + p * lam * (1 - math.exp(-mu * t)) / mu)
    assert constant(tree).reliability == pytest.approx(exact, rel=1e-6)


@pytest.mark.parametrize("waiting", ["hot", "warm one", "warm fit"])
def test_a_spare_that_ages_as_if_operating_is_active_parallel(weibull, waiting):
    if waiting == "hot":
        spare, states = unit("b", weibull), {}
    elif waiting == "warm one":
        spare, states = unit("b", weibull, warm=1.0), {"b": "warm"}
    else:
        # A fit to warm data identical to the operating fit, so age transfers by inversion.
        spare = part("b", weibull, state_models={"warm": {"source": weibull}})
        states = {"b": "warm"}
    tree = moded(root(standby([unit("a", weibull), spare])), nominal=states)
    r = sf(weibull, 500)
    assert constant(tree).reliability == pytest.approx(1 - (1 - r) ** 2, rel=1e-6)


def test_a_warm_estimate_of_zero_is_cold_standby(weibull):
    warm = moded(
        root(standby([unit("a", weibull), unit("b", weibull, warm=0.0)])), nominal={"b": "warm"}
    )
    cold = moded(
        root(standby([unit("a", weibull), unit("b", weibull, cold=0.0)])), nominal={"b": "cold"}
    )
    assert constant(warm).reliability == pytest.approx(constant(cold).reliability, rel=1e-12)
    # Spares extend life beyond one unit.
    assert constant(cold).reliability > sf(weibull, 500)


def test_two_warm_spares_with_an_imperfect_switch_match_simulation(exponential):
    lam, p, m = rate(exponential), 0.9, 0.5
    switch = {"kind": "specified", "value": p, "basis": "Test"}
    tree = moded(
        root(
            standby(
                [
                    unit("a", exponential),
                    unit("b", exponential, warm=m),
                    unit("c", exponential, warm=m),
                ],
                switch,
            )
        ),
        nominal={"b": "warm", "c": "warm"},
    )
    t = 500.0
    rng = np.random.default_rng(7)
    n = 400_000
    life_a = rng.exponential(1 / lam, n)
    wait_b, wait_c = rng.exponential(1 / (m * lam), (2, n))
    run_b, run_c = rng.exponential(1 / lam, (2, n))
    ok1, ok2 = rng.random((2, n)) < p
    end = life_a.copy()
    # At each failure the switch picks the first spare still working.
    b_up = wait_b > end
    c_up = wait_c > end
    choose_b = b_up
    choose_c = ~b_up & c_up
    first = ok1 & (choose_b | choose_c)
    after_first = np.where(choose_b, end + run_b, np.where(choose_c, end + run_c, end))
    end2 = np.where(first, after_first, end)
    # Only after B: C may follow if it is still waiting.
    second = first & choose_b & (wait_c > end2) & ok2
    end3 = np.where(second, end2 + run_c, end2)
    simulated = float(np.mean(end3 > t))
    standard = math.sqrt(simulated * (1 - simulated) / n)
    assert constant(tree).reliability == pytest.approx(simulated, abs=4 * standard)


def test_a_phase_with_the_whole_group_dormant_shifts_its_life(exponential):
    lam = rate(exponential)
    a = unit("a", exponential, cold=0.0)
    b = unit("b", exponential, cold=0.0)
    tree = moded(root(standby([a, b])), launch={"a": "cold", "b": "cold"}, cruise={"b": "cold"})
    result = run(tree, [phase("Launch", 100, mode="launch"), phase("Cruise", 400, mode="cruise")])
    x = lam * 400
    assert result.reliability == pytest.approx(math.exp(-x) * (1 + x), rel=1e-6)
    rows = result.phase_elements
    assert rows.Element.tolist() == ["Pumps", "Pumps"]
    assert rows.State.tolist() == ["Cold", "On"]
    assert rows.Model.tolist() == [
        "Cold · spare waits cold · switch 1",
        "On · spare waits cold · switch 1",
    ]
    # The group is one element for importance and cut sets.
    assert result.importance["Element ID"].tolist() == ["g"]
    assert result.cut_sets.Elements.tolist() == ["Pumps"]
    trail = result.comparison.set_index("Block")
    assert np.isnan(trail.loc["Unit a", "Reliability"])
    assert "standby group" in s.substitution(result.tree["children"][0]["children"][0], result)


def test_off_active_unit_fails_the_group_in_that_phase(exponential):
    a = unit("a", exponential, off=0.0)
    # A spare switched in runs in the active unit's state, so it needs that state's model too.
    b = unit("b", exponential, cold=0.0, off=0.0)
    tree = moded(root(standby([a, b])), idle={"a": "off", "b": "cold"}, cruise={"b": "cold"})
    result = run(tree, [phase("Idle", 10, mode="idle"), phase("Cruise", 100, mode="cruise")])
    assert result.reliability == 0


def test_standby_groups_hold_single_elements(exponential):
    nested = standby([unit("a", exponential), root(unit("b", exponential))])
    nested["children"][1]["id"] = "inner"
    with pytest.raises(ValueError, match="standby members must be parts"):
        constant(root(nested))
    with pytest.raises(ValueError, match="1 to 3 spares"):
        constant(root(standby([unit("a", exponential)])))
    with pytest.raises(ValueError, match="switch"):
        constant(root(standby([unit("a", exponential), unit("b", exponential)], switch=None)))
    with pytest.raises(ValueError, match="working-count requirement"):
        run(
            moded(
                root(standby([unit("a", exponential), unit("b", exponential)])),
                launch=({}, {"g": {"k": 1}}),
            ),
            [phase("Launch", 10, mode="launch")],
        )


def test_demand_reliability_from_a_test_uses_its_lower_bound():
    zero = validate_demand(
        {"kind": "test", "trials": 22, "failures": 0, "confidence": 90}, "Switch"
    )
    assert zero["value"] == pytest.approx(0.1 ** (1 / 22), rel=1e-10)
    assert zero["estimate"] == 1.0
    one = validate_demand({"kind": "test", "trials": 50, "failures": 1, "confidence": 95}, "Switch")
    assert float(one["value"]) < 49 / 50
    stated = validate_demand({"kind": "specified", "value": 0.99, "basis": "Spec"}, "Switch")
    assert stated == {"kind": "specified", "value": 0.99, "basis": "Spec"}
    for bad, message in [
        ({"kind": "specified", "value": 0}, "above 0"),
        ({"kind": "test", "trials": 3, "failures": 4, "confidence": 90}, "no more failures"),
        ({"kind": "test", "trials": 3, "failures": 3, "confidence": 90}, "lower bound is zero"),
        ({"kind": "test", "trials": 3, "failures": 0, "confidence": 100}, "below 100"),
        ({"kind": "other"}, "pass/fail"),
    ]:
        with pytest.raises(ValueError, match=message):
            validate_demand(bad, "Switch")


def deploy_item(node_id="d", source=None, p=0.95, **models):
    node = {
        "id": node_id,
        "kind": "part",
        "name": "Release",
        "deployment": {"demand": {"kind": "specified", "value": p, "basis": "Pyro data"}},
        **({"source": source} if source else {}),
    }
    if models:
        node["state_models"] = {k: {"estimate": v} for k, v in models.items()}
    return node


def test_a_deployment_item_deploys_once_at_the_end_of_its_storage(weibull, exponential):
    lam = rate(exponential)
    tree = moded(
        root(part("a", weibull), deploy_item()),
        operations={"d": "deployed"},
    )
    phases = [phase("Launch", 100), phase("Operations", 400, mode="operations")]
    result = run(tree, phases)
    assert result.reliability == pytest.approx(0.95 * sf(weibull, 500), rel=1e-10)
    rows = result.phase_elements[result.phase_elements.Element == "Release"]
    assert rows.State.tolist() == ["Un-deployed", "Deployed"]
    assert rows["Working at phase end"].tolist() == pytest.approx([0.95, 0.95])
    assert rows.Model.iloc[0].endswith("deploys at phase end, 0.95 stated")
    # Stored with a lifetime model, it ages by its Off model until it deploys.
    stored = moded(
        root(part("a", weibull), deploy_item(source=exponential, off=0.5)),
        operations={"d": "deployed"},
    )
    result = run(stored, phases)
    deploys = 0.95 * math.exp(-0.5 * lam * 100)
    assert result.reliability == pytest.approx(deploys * sf(weibull, 500), rel=1e-8)
    assert result.comparison.Rule.iloc[2] == "Launch: Deployment item · Operations: Not required"
    with pytest.raises(ValueError, match="off model"):
        run(moded(root(deploy_item(source=exponential)), operations={"d": "deployed"}), phases)


def test_deployment_states_belong_to_deployment_items(weibull):
    phases = [phase("Launch", 1), phase("Ops", 1, mode="ops"), phase("Stow", 1, mode="stow")]
    tree = moded(
        root(part("a", weibull), deploy_item()),
        ops={"d": "deployed"},
        stow={"d": "undeployed"},
    )
    with pytest.raises(ValueError, match="stowed again"):
        run(tree, phases)
    with pytest.raises(ValueError, match="only a deployment item"):
        run(
            moded(root(part("a", weibull)), launch={"a": "deployed"}),
            [phase("Launch", 1, mode="launch")],
        )
    with pytest.raises(ValueError, match="Un-deployed or Deployed"):
        run(moded(root(deploy_item()), launch={"d": "on"}), [phase("Launch", 1, mode="launch")])
    # Deployed before the mission: absent throughout.
    early = run(
        moded(root(part("a", weibull), deploy_item()), nominal={"d": "deployed"}),
        [phase("Ops", 500)],
    )
    assert early.reliability == pytest.approx(sf(weibull, 500), rel=1e-10)


def test_a_hot_spare_has_the_intervals_of_active_parallel(weibull):
    """Shared-fit sensitivities through the standby quadrature match the closed form."""
    tree = root(standby([unit("a", weibull), unit("b", weibull)]))
    pair = root(
        {"id": "p", "kind": "parallel", "name": "Pair", "children": tree["children"][0]["children"]}
    )
    hot, parallel = constant(tree), constant(pair)
    assert hot.uncertainty["status"] == parallel.uncertainty["status"] == "available"
    assert hot.uncertainty["target_standard_error"] == pytest.approx(
        parallel.uncertainty["target_standard_error"], rel=1e-4
    )
    expected = np.interp(hot.curves.Time, parallel.curves.Time, parallel.curves.R_lower)
    # Near zero age the bounds round to one and are undefined; compare where both exist.
    shown = np.isfinite(hot.curves.R_lower) & np.isfinite(expected)
    assert shown.sum() > 300
    np.testing.assert_allclose(hot.curves.R_lower[shown], expected[shown], atol=1e-4)
    # A warm fit identical to the operating fit is the same evidence: one group, same interval.
    fitted = part("b", weibull, state_models={"warm": {"source": weibull}})
    warm = constant(moded(root(standby([unit("a", weibull), fitted])), nominal={"b": "warm"}))
    assert len(warm.uncertainty["groups"]) == 1
    assert warm.uncertainty["target_standard_error"] == pytest.approx(
        parallel.uncertainty["target_standard_error"], rel=1e-4
    )


def test_a_deployment_probability_is_a_fixed_input(weibull):
    phases = [phase("Launch", 100), phase("Operations", 400, mode="operations")]
    deployed = run(
        moded(root(part("a", weibull), deploy_item()), operations={"d": "deployed"}), phases
    )
    alone = run(root(part("a", weibull)), phases)
    assert deployed.uncertainty["target_standard_error"] == pytest.approx(
        0.95 * alone.uncertainty["target_standard_error"], rel=1e-6
    )
    assert any("deployment probabilities are fixed inputs" in n for n in deployed.notices)
