"""Phased missions: modes, element states, cumulative exposure and phase-dependent requirements."""

from copy import deepcopy

import numpy as np
import pytest
from test_mission_workspace import prediction, run_for

import system_reliability as s
from analysis import distribution_values, fit_models, sample_data
from mission_workspace import new_profile, source_from_run
from projects import DEFAULT_SETTINGS


@pytest.fixture(scope="module")
def fits():
    return fit_models(sample_data(), ["Weibull", "Exponential"])


@pytest.fixture(scope="module")
def weibull(fits):
    return source_from_run(run_for(fits, DEFAULT_SETTINGS), "Weibull")


@pytest.fixture(scope="module")
def exponential(fits):
    return source_from_run(run_for(fits, DEFAULT_SETTINGS), "Exponential")


def sf(source, age):
    dist = s.distribution(source)
    return float(distribution_values(dist, np.array([age]), "SF")[0])


def part(node_id, source, **extra):
    return {"id": node_id, "kind": "part", "name": "Unit " + node_id, "source": source, **extra}


def phase(name, duration, unit="hours", mode="nominal", profile=None):
    return {
        "id": name.lower(),
        "name": name,
        "duration": duration,
        "unit": unit,
        "mode": mode,
        "profile": profile,
    }


def moded(tree, **modes):
    """The design with named modes; each value is (states) or (states, requirements)."""
    out = []
    for key, value in modes.items():
        states, requirements = value if isinstance(value, tuple) else (value, {})
        out.append({"id": key, "name": key.title(), "states": states, "requirements": requirements})
    return {**tree, "modes": out}


def run(tree, phases, unit="hours"):
    return s.calculate(
        {**s.SETTINGS, "tree": tree, "unit": unit, "phased_mission": {"phases": phases}}, s.VIEW
    )


def test_one_phase_all_on_matches_the_constant_calculation(weibull):
    tree = {
        "id": "root",
        "kind": "koon",
        "k": 2,
        "name": "Pumps",
        "children": [part(str(i), weibull) for i in range(3)],
    }
    phased = run(tree, [phase("Cruise", 800)])
    constant = s.calculate({**s.SETTINGS, "tree": tree}, {**s.VIEW, "mission": 800, "horizon": 800})
    assert phased.target == phased.horizon == 800
    assert phased.reliability == pytest.approx(constant.reliability, rel=1e-12)
    np.testing.assert_allclose(
        phased.curves.R,
        np.interp(phased.curves.Time, constant.curves.Time, constant.curves.R),
        rtol=1e-9,
    )
    assert phased.phases["Reliability at phase end"].tolist() == pytest.approx(
        [constant.reliability]
    )
    # Sensitivities through the mission calculation reproduce the closed-form intervals.
    assert phased.uncertainty["status"] == "available"
    for key in ("target_standard_error", "target_lower", "target_upper"):
        assert phased.uncertainty[key] == pytest.approx(constant.uncertainty[key], rel=1e-5)
    # Splitting a phase in two changes nothing while the state is the same.
    split = run(tree, [phase("Early", 300), phase("Late", 500)])
    assert split.reliability == pytest.approx(constant.reliability, rel=1e-10)
    assert split.phases["Conditional phase reliability"].prod() == pytest.approx(
        constant.reliability
    )


def test_warm_and_cold_estimates_scale_the_operating_rate(weibull):
    models = {
        "warm": {"estimate": 0.5, "basis": "Vendor note"},
        "cold": {"estimate": 0.0, "basis": ""},
    }
    spare = part("b", weibull, state_models=deepcopy(models))
    tree = {
        "id": "root",
        "kind": "series",
        "name": "Pair",
        "children": [part("a", weibull), spare],
    }
    result = run(
        moded(tree, launch={"b": "cold"}, cruise={"b": "warm"}),
        [
            phase("Launch", 50, mode="launch"),
            phase("Cruise", 400, mode="cruise"),
            phase("Ops", 300),
        ],
    )
    # Cold with factor 0 does not age; warm ages at half the operating rate. A dormant element
    # still counts toward its group's requirement.
    a, b = sf(weibull, 750), sf(weibull, 0.5 * 400 + 300)
    assert result.reliability == pytest.approx(a * b, rel=1e-10)
    rows = result.phase_elements[result.phase_elements["Element ID"] == "b"]
    assert rows.State.tolist() == ["Cold", "Warm", "On"]
    assert rows.Model.tolist() == [
        "Cold estimate × 0",
        "Warm estimate × 0.5",
        "Operating model",
    ]
    assert rows["Age at phase end"].tolist() == pytest.approx([0, 200, 500])
    assert rows["Working at phase end"].iloc[0] == 1
    text = s.substitution(spare, result)
    assert "Cruise: Warm, Warm estimate × 0.5, age 200" in text
    with pytest.raises(ValueError, match="Unit a: set a cold model"):
        run(moded(tree, off={"a": "cold"}), [phase("Launch", 50, mode="off")])


def test_a_state_fit_takes_over_by_equal_survival(weibull, exponential):
    unit = part("a", weibull, state_models={"cold": {"source": exponential}})
    result = run(
        moded(unit, dormant={"a": "cold"}),
        [phase("Ops", 200), phase("Dormant", 5000, mode="dormant"), phase("Ops again", 100)],
    )
    exp = s.distribution(exponential)
    after_ops = sf(weibull, 200)
    # The cold fit starts at the age with the same survival, so survival is continuous.
    cold_age = -np.log(after_ops) / exp.Lambda
    after_cold = sf(exponential, cold_age + 5000)
    wb = s.distribution(weibull)
    back = wb.alpha * (-np.log(after_cold)) ** (1 / wb.beta) + getattr(wb, "gamma", 0)
    assert result.reliability == pytest.approx(sf(weibull, back + 100), rel=1e-8)
    ends = result.phases["Reliability at phase end"].tolist()
    assert ends == pytest.approx([after_ops, after_cold, result.reliability], rel=1e-9)
    at = result.curves.set_index("Time").R
    assert at[200.0] == pytest.approx(after_ops, rel=1e-9)
    assert at[5200.0] == pytest.approx(after_cold, rel=1e-9)
    ages = result.phase_elements["Age at phase end"].tolist()
    assert ages[1] == pytest.approx(cold_age + 5000)
    assert result.phase_elements.Model.iloc[1] == "Cold fit · Exponential"


def test_a_dormant_spare_beside_working_units_needs_a_standby_group(weibull):
    cold = {"cold": {"estimate": 0.1, "basis": "Vendor note"}}
    pair = {
        "id": "root",
        "kind": "parallel",
        "name": "Pump pair",
        "children": [part("a", weibull, state_models=cold), part("b", weibull, state_models=cold)],
    }
    with pytest.raises(ValueError, match="Pump pair: Unit b is Cold beside working members"):
        run(moded(pair, nominal={"b": "cold"}), [phase("Ops", 100)])
    # A mode's K requirement makes a series group active redundancy too.
    chain = {**pair, "kind": "series"}
    with pytest.raises(ValueError, match="does not switch spares in"):
        run(
            moded(chain, ops=({"b": "cold"}, {"root": {"k": 1}})),
            [phase("Ops", 100, mode="ops")],
        )
    # The whole group dormant, a dormant member in series and an Off member are not spares.
    both = run(moded(pair, store={"a": "cold", "b": "cold"}), [phase("Store", 100, mode="store")])
    assert both.reliability == pytest.approx(1 - (1 - sf(weibull, 10)) ** 2, rel=1e-10)
    series = run(moded(chain, nominal={"b": "cold"}), [phase("Ops", 100)])
    assert series.reliability == pytest.approx(sf(weibull, 100) * sf(weibull, 10), rel=1e-10)
    off = {
        **pair,
        "children": [
            part("a", weibull),
            part("b", weibull, state_models={"off": {"estimate": 0.0, "basis": ""}}),
        ],
    }
    lone = run(moded(off, nominal={"b": "off"}), [phase("Ops", 100)])
    assert lone.reliability == pytest.approx(sf(weibull, 100), rel=1e-10)


def test_profiles_repeat_with_duty_and_unit_conversion(weibull):
    profile = new_profile(weibull, "Orbit")
    profile["rows"] = [
        dict(Block="Sunlit", Duration=100.0, Duty=0.25),
        dict(Block="Eclipse", Duration=50.0, Duty=0.0),
    ]
    tree = part("a", weibull)
    # 375 hours is 2.5 orbits: 2 x 25 operating hours, then 18.75 of the next 25.
    result = run(tree, [phase("Orbit", 375, profile=profile)])
    assert result.reliability == pytest.approx(sf(weibull, 68.75), rel=1e-12)
    in_days = {
        **deepcopy(profile),
        "unit": "days",
        "rows": [
            dict(Block="Sunlit", Duration=100 / 24, Duty=0.25),
            dict(Block="Eclipse", Duration=50 / 24, Duty=0.0),
        ],
    }
    same = run(tree, [phase("Orbit", 375 / 24, unit="days", profile=in_days)], unit="days")
    assert same.reliability == pytest.approx(result.reliability, rel=1e-12)
    assert same.target == pytest.approx(375 / 24)
    # Duty applies only when On: a warm spare ages at its factor through the whole profile.
    warm = part("a", weibull, state_models={"warm": {"estimate": 0.1, "basis": ""}})
    spare = run(moded(warm, w={"a": "warm"}), [phase("Orbit", 375, profile=profile, mode="w")])
    assert spare.reliability == pytest.approx(sf(weibull, 37.5), rel=1e-12)


def test_alt_profiles_match_the_mission_workspace():
    from alt import ALT_SETTINGS, ALT_VIEW, alt_example, fit_alt

    fit = fit_alt(alt_example(), ["Weibull / Exponential"])
    source = source_from_run(run_for(fit, ALT_SETTINGS, ALT_VIEW), "Weibull / Exponential")
    rows = [
        dict(Block="Hot", Duration=10.0, Duty=1.0, Stress1=70.0),
        dict(Block="Idle", Duration=30.0, Duty=0.2, Stress1=120.0),
    ]
    expected, settings = prediction(source, deepcopy(rows), repetitions=2.5)
    profile = settings["profile"]
    result = run(part("a", source), [phase("Duty cycle", 100, profile=profile)])
    assert result.reliability == pytest.approx(expected.timeline.Reliability.iloc[-1], rel=1e-9)
    # Without a profile the element runs at the model's use stress.
    constant = run(part("a", source), [phase("Use", 100)])
    assert constant.reliability == pytest.approx(sf(source, 100), rel=1e-12)
    # ALT fits move in their own parameters, so intervals follow the profile's stresses too.
    plain = s.calculate(
        {**s.SETTINGS, "tree": part("a", source)}, {**s.VIEW, "mission": 100, "horizon": 100}
    )
    assert constant.uncertainty["target_standard_error"] == pytest.approx(
        plain.uncertainty["target_standard_error"], rel=1e-5
    )
    assert result.uncertainty["status"] == "available"
    assert result.uncertainty["target_standard_error"] > 0


def test_saved_runs_report_and_validate_phases(weibull):
    tree = {"id": "root", "kind": "series", "name": "String", "children": [part("a", weibull)]}
    result = run(tree, [phase("Ascent", 10), phase("Cruise", 90)])
    packed = s.pack_result(result)
    assert packed["phased_mission"]["phases"][1]["name"] == "Cruise"
    restored = s.unpack_result(packed)
    assert restored.phases.Phase.tolist() == ["Ascent", "Cruise"]
    summary, _, sections, notes = s.report_sections(
        {"result": packed, "view": {"plot_view": "Survival", "show_ci": True}}
    )
    assert summary.Value.iloc[0] == "100 hours"
    assert "Phased mission, 2 phases" in summary.Value.tolist()[3]
    names = [name for name, _ in sections]
    assert {"Mission phases", "Element states by phase"} <= set(names)
    assert any("equal survival" in note for note in notes)
    # A constant result still packs without phase tables.
    plain = s.unpack_result(s.pack_result(s.calculate({**s.SETTINGS, "tree": tree}, s.VIEW)))
    assert plain.phases.empty and not hasattr(plain, "phased_mission")
    for phases, message in [
        ([], "at least one|between 1 and"),
        ([phase("A", 1), phase("A", 2)], "distinct identity"),
        ([phase("A", 0)], "greater than zero"),
        ([phase("A", 1, unit="weeks")], "duration unit"),
        ([phase(str(i), 1) for i in range(21)], "between 1 and 20"),
        ([phase("A", 1, unit="cycles")], "cannot convert cycles"),
    ]:
        with pytest.raises(ValueError, match=message):
            run(tree, phases)


def test_a_mission_travels_with_the_tool_request():
    from test_integration_bridge import request as life_request
    from test_subsystems import pump, system_request

    from integration_bridge import calculate_life, calculate_tool

    life = calculate_life(life_request())["run"]
    tree = {"id": "root", "kind": "series", "name": "Loop", "children": [pump("a", life)]}
    req = system_request(life, "loop", tree)
    req["dependencies"]["mission"] = {"phases": [phase("Ascent", 10), phase("Cruise", 90)]}
    saved = calculate_tool(req)["run"]
    assert saved["settings"]["phased_mission"]["phases"][1]["duration"] == 90
    assert saved["result"]["target"] == 100
    assert saved["result"]["uncertainty"]["status"] == "available"
    req["dependencies"]["tree"] = moded(tree, w={"a": "warm"})
    req["dependencies"]["mission"] = {"phases": [phase("Ascent", 10, mode="w")]}
    with pytest.raises(ValueError, match="set a warm model"):
        calculate_tool(req)
    req["dependencies"]["extra"] = {}
    with pytest.raises(ValueError, match="installed-part diagram"):
        calculate_tool(req)


def test_state_models_resolve_against_their_owner_and_condition():
    from test_integration_bridge import request as life_request
    from test_subsystems import pump

    from integration_bridge import calculate_life
    from integration_tools import resolved_tree

    life = calculate_life(life_request())["run"]
    parts = [{"id": "part-1", "name": "Pump", "revision": "A"}]
    reference = {"run_id": "state-run", "model": "Weibull"}

    def resolve(models, condition="cold", owner="part-1"):
        # The state fit is a separate saved run; the operating fit stays the Part's own.
        run = {
            **life,
            "id": "state-run",
            "condition": condition,
            "owner": {**life["owner"], "id": owner},
        }
        node = {**pump("a", life), "state_models": models}
        return resolved_tree(node, {life["id"]: life, "state-run": run}, parts)

    warm = {"estimate": 0.25, "basis": "Similar units"}
    tree = resolve({"warm": warm, "cold": {"reference": reference}})
    assert tree["state_models"]["warm"] == warm
    assert tree["state_models"]["cold"]["source"]["run_id"] == "state-run"
    # A saved design's resolved tree (redrawn as a diagram) resolves again from the run itself.
    sent = {"cold": {"source": {**tree["state_models"]["cold"]["source"], "unit": "forged"}}}
    assert resolve(sent)["state_models"] == {"cold": tree["state_models"]["cold"]}
    with pytest.raises(ValueError, match="marked as cold"):
        resolve(sent, "operating")
    assert "state_models" not in resolve({})
    with pytest.raises(ValueError, match="this item"):
        resolve({"cold": {"reference": reference}}, owner="another-part")
    for models, condition, message in [
        ({"cold": {"reference": reference}}, "operating", "marked as cold"),
        ({"warm": {"estimate": 2, "basis": ""}}, "cold", "between 0 and 1"),
        ({"storage": warm}, "cold", "unsupported state models"),
        ({"warm": "half"}, "cold", "estimate or a fitted model"),
    ]:
        with pytest.raises(ValueError, match=message):
            resolve(models, condition)


def test_a_parent_phase_selects_a_subsystem_mode():
    from test_integration_bridge import request as life_request
    from test_subsystems import block, pump, system_request

    from integration_bridge import calculate_life, calculate_tool

    life = calculate_life(life_request())["run"]
    warm = {"warm": {"estimate": 0.5, "basis": "Similar units"}}
    loop = {
        "id": "root",
        "kind": "series",
        "name": "Cooling loop",
        "children": [
            {**pump("a", life), "state_models": warm},
            {**pump("b", life), "state_models": warm},
        ],
        "modes": [
            {"id": "spare", "name": "B warm", "states": {"b": "warm"}, "modes": {}},
            {
                "id": "both",
                "name": "Either one",
                "states": {},
                "requirements": {"root": {"k": 1}},
                "modes": {},
            },
        ],
    }
    loop_run = calculate_tool(system_request(life, "loop", loop))["run"]
    assert loop_run["settings"]["tree"]["modes"][0]["states"] == {"b": "warm"}
    top = {
        "id": "top-root",
        "kind": "series",
        "name": "Spacecraft",
        "children": [block("L", loop_run)],
    }

    def mission(choice, duration=300):
        modes = [{"id": "cruise", "name": "Cruise", "modes": {"L": choice}}]
        req = system_request(life, "top", {**top, "modes": modes}, [loop_run])
        req["dependencies"]["mission"] = {"phases": [phase("Cruise", duration, mode="cruise")]}
        return calculate_tool(req)["run"]

    run = mission("spare")
    elements = s.unpack_result(run["result"]).phase_elements.set_index("Element ID")
    assert elements.loc["L/b", "State"] == "Warm"
    assert elements.loc["L/a", "State"] == "On"
    a, b = elements.loc["L/a", "Working at phase end"], elements.loc["L/b", "Working at phase end"]
    assert run["result"]["reliability"] == pytest.approx(a * b, rel=1e-12)
    # The warm spare's age is half the operating pump's.
    assert elements.loc["L/b", "Age at phase end"] == pytest.approx(
        elements.loc["L/a", "Age at phase end"] / 2
    )
    # Requirements in a subsystem's mode name its blocks by their inserted IDs.
    both = mission("both")
    both_elements = s.unpack_result(both["result"]).phase_elements.set_index("Element ID")
    a, b = (both_elements.loc[f"L/{x}", "Working at phase end"] for x in "ab")
    assert both["result"]["reliability"] == pytest.approx(1 - (1 - a) * (1 - b), rel=1e-12)
    uniform = s.unpack_result(mission("all:warm")["result"]).phase_elements
    assert set(uniform.State) == {"Warm"}
    with pytest.raises(ValueError, match="set a cold model"):
        mission("all:cold")
    with pytest.raises(ValueError, match="not in its design"):
        mission("safe")
    loop["modes"] = [{"id": "all:on", "name": "Clash", "states": {}, "modes": {}}]
    with pytest.raises(ValueError, match="distinct identity"):
        calculate_tool(system_request(life, "loop", loop))


def test_phases_and_subsystems_find_modes_by_name():
    from test_integration_bridge import request as life_request
    from test_subsystems import block, pump, system_request

    from integration_bridge import calculate_life, calculate_tool

    life = calculate_life(life_request())["run"]
    warm = {"warm": {"estimate": 0.5, "basis": "Similar units"}}
    loop = {
        "id": "root",
        "kind": "series",
        "name": "Cooling loop",
        "children": [
            {**pump("a", life), "state_models": warm},
            {**pump("b", life), "state_models": warm},
        ],
        "modes": [{"id": "m1", "name": "Cruise", "states": {"b": "warm"}, "modes": {}}],
    }
    loop_run = calculate_tool(system_request(life, "loop", loop))["run"]
    top = {
        "id": "top-root",
        "kind": "series",
        "name": "Spacecraft",
        "children": [block("L", loop_run)],
    }

    def states(mode, modes=None):
        req = system_request(
            life, "top", {**top, **({"modes": modes} if modes else {})}, [loop_run]
        )
        req["dependencies"]["mission"] = {"phases": [phase("Phase", 300, mode=mode)]}
        run = calculate_tool(req)["run"]
        table = s.unpack_result(run["result"]).phase_elements.set_index("Element ID")
        return table.loc["L/b", "State"], s.unpack_result(run["result"]).phases.Mode.iloc[0]

    # The top design has no Cruise mode: it runs its Nominal as Cruise, and the loop follows the name.
    assert states("cruise") == ("Warm", "cruise")
    # The loop has no Launch mode, so it runs its Nominal.
    assert states("Launch") == ("On", "Launch")
    # A parent's own mode of that name, and its explicit choice for the subsystem, take precedence.
    assert states("Cruise", [{"id": "c", "name": "Cruise", "modes": {"L": "all:on"}}])[0] == "On"
    assert states("Cruise", [{"id": "c", "name": "Cruise", "modes": {}}])[0] == "Warm"
    for modes in (
        [
            {"id": "x", "name": "Cruise", "states": {}},
            {"id": "y", "name": " cruise ", "states": {}},
        ],
        [{"id": "x", "name": "Nominal", "states": {}}],
    ):
        with pytest.raises(ValueError, match="distinct name"):
            calculate_tool(system_request(life, "loop", {**loop, "modes": modes}))


def test_requirements_that_change_by_phase_are_exact(weibull):
    """Launch needs both pumps; cruise needs either. A launch failure fails the mission."""
    pair = {
        "id": "pair",
        "kind": "parallel",
        "name": "Pair",
        "children": [part("a", weibull), part("b", weibull)],
    }
    tree = moded(pair, launch=({}, {"pair": {"k": 2}}))
    result = run(tree, [phase("Launch", 100, mode="launch"), phase("Cruise", 400)])
    r1, r2 = sf(weibull, 100), sf(weibull, 500)
    exact = r1 * r1 - (r1 - r2) ** 2
    assert result.reliability == pytest.approx(exact, rel=1e-10)
    # Reliability at the end of the mission alone would ignore the launch requirement.
    assert result.reliability < 1 - (1 - r2) ** 2
    assert result.phases["Reliability at phase end"].tolist() == pytest.approx(
        [r1 * r1, exact], rel=1e-10
    )
    assert result.phases.Mode.tolist() == ["Launch", "Nominal"]
    at = result.curves.set_index("Time").R
    assert at[100.0] == pytest.approx(r1 * r1, rel=1e-10)
    assert result.comparison.Rule.iloc[0] == "Launch: Series · Cruise: Parallel"
    assert "phased decision diagram" in s.substitution(result.tree, result)
    # Not required in launch: the pair cannot fail then, though its pumps still age.
    relaxed = run(
        moded(pair, off=({}, {"pair": {"required": False}})),
        [phase("Launch", 100, mode="off"), phase("Cruise", 400)],
    )
    assert relaxed.reliability == pytest.approx(1 - (1 - r2) ** 2, rel=1e-10)
    assert relaxed.phase_elements.Required.tolist() == [False, True, False, True]
    with pytest.raises(ValueError, match="K must be between"):
        run(moded(pair, bad=({}, {"pair": {"k": 3}})), [phase("Launch", 1, mode="bad")])


def test_the_constant_calculation_uses_the_nominal_mode(weibull):
    spare = part("b", weibull, state_models={"warm": {"estimate": 0.5, "basis": "x"}})
    pair = {
        "id": "pair",
        "kind": "series",
        "name": "Pair",
        "children": [part("a", weibull), spare],
    }
    result = s.calculate(
        {**s.SETTINGS, "tree": moded(pair, nominal={"b": "warm"})}, {**s.VIEW, "mission": 200}
    )
    assert result.reliability == pytest.approx(sf(weibull, 200) * sf(weibull, 100), rel=1e-10)
    assert result.uncertainty["status"] == "available"
    assert any("fixed inputs" in note for note in result.notices)
    assert "Warm for the whole evaluation" in s.substitution(result.tree["children"][1], result)
    plain = s.calculate({**s.SETTINGS, "tree": pair}, {**s.VIEW, "mission": 200})
    assert plain.uncertainty["status"] == "available"


def test_a_mode_follows_nominal_requirements_unless_it_sets_its_own(weibull):
    pair = {
        "id": "pair",
        "kind": "parallel",
        "name": "Pair",
        "children": [part("a", weibull), part("b", weibull)],
    }
    tree = moded(
        pair,
        nominal=({}, {"pair": {"k": 2}}),
        cruise={},
        designed=({}, {"pair": {"required": True}}),
    )
    r = sf(weibull, 300)
    assert run(tree, [phase("Cruise", 300, mode="cruise")]).reliability == pytest.approx(r * r)
    designed = run(tree, [phase("Cruise", 300, mode="designed")])
    assert designed.reliability == pytest.approx(1 - (1 - r) ** 2)


def test_an_off_element_ages_by_its_off_model_but_cannot_count(weibull):
    off = {"off": {"estimate": 0.1, "basis": "Unpowered storage"}}
    pair = {
        "id": "pair",
        "kind": "parallel",
        "name": "Pair",
        "children": [part("a", weibull), part("b", weibull, state_models=off)],
    }
    tree = moded(pair, solo={"b": "off"})
    result = run(tree, [phase("Launch", 100, mode="solo"), phase("Cruise", 400)])
    # Launch needs A alone; afterwards either pump, with B 10 hours old at the switch.
    a1, a2, b2 = sf(weibull, 100), sf(weibull, 500), sf(weibull, 410)
    assert result.reliability == pytest.approx(a2 + (a1 - a2) * b2, rel=1e-10)
    rows = result.phase_elements.set_index(["Element ID", "Phase"])
    assert rows.loc[("b", "Launch"), "State"] == "Off"
    assert rows.loc[("b", "Launch"), "Model"] == "Off estimate × 0.1"
    # In the constant calculation an element that is Off contributes nothing.
    constant = s.calculate(
        {**s.SETTINGS, "tree": moded(pair, nominal={"b": "off"})}, {**s.VIEW, "mission": 200}
    )
    assert constant.reliability == pytest.approx(sf(weibull, 200), rel=1e-10)
    assert "cannot meet any requirement" in s.substitution(constant.tree["children"][1], constant)
    with pytest.raises(ValueError, match="set an off model"):
        run(moded(pair, solo={"a": "off"}), [phase("Launch", 100, mode="solo")])


def _random_design(rng, elements):
    """A two-level design: a series root over groups of 1-3 parts."""
    groups, i = [], 0
    while i < elements:
        size = min(int(rng.integers(1, 4)), elements - i)
        kids = [{"id": f"e{i + j}", "kind": "part", "name": f"E{i + j}"} for j in range(size)]
        groups.append(
            {
                "id": f"g{len(groups)}",
                "kind": "parallel",
                "name": f"G{len(groups)}",
                "children": kids,
            }
        )
        i += size
    return {"id": "root", "kind": "series", "name": "Root", "children": groups}


@pytest.mark.parametrize("seed", range(6))
def test_the_phased_diagram_matches_brute_force(seed):
    import itertools

    from system_mission import PhasedSystem, _apply

    rng = np.random.default_rng(seed)
    tree = _random_design(rng, 5)
    phases = 3
    logic = []
    for _ in range(phases):
        # Each phase draws its own requirement for every group.
        def visit(node):
            if node["kind"] == "part":
                return dict(node)
            n = len(node["children"])
            choice = rng.integers(0, 3)
            req = {"required": False} if choice == 0 else {"k": int(rng.integers(1, n + 1))}
            out = _apply(node, req)
            out["children"] = [visit(c) for c in node["children"]]
            return out

        logic.append({"tree": visit(tree), "states": {}, "mode": "m"})
    if seed % 2:
        # An element that is Off in the middle phase cannot count toward it.
        group = logic[1]["tree"]["children"][0]
        group["children"][0]["off"] = True
    ends = [1.0, 2.5, 4.0]
    bounds = list(zip([0.0, *ends[:-1]], ends, strict=True))
    rates = rng.uniform(0.05, 0.4, 5)
    leaves = {
        f"e{i}": (
            lambda t, lam=lam: (np.exp(-lam * np.asarray(t)), lam * np.exp(-lam * np.asarray(t)))
        )
        for i, lam in enumerate(rates)
    }
    system = PhasedSystem(logic, leaves, bounds)
    exact = system.reliability(np.array(ends))
    for last in range(phases):
        total = 0.0
        for fates in itertools.product(range(last + 2), repeat=5):
            # fates[i] = phases element i survives (last + 1 means it survives them all).
            p = 1.0
            for i, count in enumerate(fates):
                before = 1.0 if count == 0 else np.exp(-rates[i] * ends[count - 1])
                after = 0.0 if count == last + 1 else np.exp(-rates[i] * ends[count])
                p *= before - after
            ok = all(
                s.evaluate(
                    logic[j]["tree"],
                    np.array([0.0]),
                    {
                        f"e{i}": (lambda t, w=float(fates[i] > j): (np.array([w]), np.array([0.0])))
                        for i in range(5)
                    },
                )[0][0]
                > 0.5
                for j in range(last + 1)
            )
            total += p * ok
        assert exact[last] == pytest.approx(total, abs=1e-12)


def test_profiles_in_minutes_convert_to_any_clock_unit():
    from mission_workspace import time_factor

    assert time_factor("minutes", "years") == pytest.approx(1 / (60 * 24 * 365.25))
    assert time_factor("seconds", "minutes") == pytest.approx(1 / 60)
    with pytest.raises(ValueError):
        time_factor("minutes", "cycles")


def test_a_part_adjusts_or_replaces_a_mission_profile(weibull):
    profile = new_profile(weibull, "Orbit")
    profile["rows"] = [
        dict(Block="Sunlit", Duration=100.0, Duty=0.25),
        dict(Block="Eclipse", Duration=50.0, Duty=0.0),
    ]
    orbit = [phase("Orbit", 375, profile=profile)]
    # Twice the duty: 2 x 50 operating hours per full orbit, then 37.5 of the next 50.
    harder = {"profile_id": profile["id"], "adjust": {"Duty": {"scale": 2, "offset": 0}}}
    result = run(part("a", weibull, profiles=[harder]), orbit)
    assert result.reliability == pytest.approx(sf(weibull, 137.5), rel=1e-12)
    # Duty stays within 0 to 1: an offset of 0.9 runs sunlit at full duty and eclipse at 0.9,
    # 145 hours per orbit, then 75 of the next 100.
    full = {"profile_id": profile["id"], "adjust": {"duty": {"scale": 1, "offset": 0.9}}}
    assert run(part("a", weibull, profiles=[full]), orbit).reliability == pytest.approx(
        sf(weibull, 365.0), rel=1e-12
    )
    # A replacement runs in place of the phase's profile, only for that part.
    always = {**new_profile(weibull, "Always on"), "id": "always"}
    always["rows"] = [dict(Block="On", Duration=10.0, Duty=1.0)]
    swapped = {"profile_id": profile["id"], "replace": always}
    tree = {
        "id": "root",
        "kind": "series",
        "name": "Pair",
        "children": [part("a", weibull, profiles=[swapped]), part("b", weibull)],
    }
    result = run(tree, orbit)
    assert result.reliability == pytest.approx(sf(weibull, 375) * sf(weibull, 68.75), rel=1e-12)
    elements = result.phase_elements.set_index("Element ID")
    assert elements.loc["a", "Profile"] == "Always on"
    assert elements.loc["b", "Profile"] == "Orbit"
    # A part's changes to another profile leave this one alone.
    other = {"profile_id": "elsewhere", "adjust": {"Duty": {"scale": 0, "offset": 0}}}
    assert run(part("a", weibull, profiles=[other]), orbit).reliability == pytest.approx(
        sf(weibull, 68.75), rel=1e-12
    )
    missing = {"profile_id": profile["id"], "adjust": {"Temperature": {"scale": 1, "offset": 5}}}
    with pytest.raises(ValueError, match="Orbit has no Temperature column"):
        run(part("a", weibull, profiles=[missing]), orbit)


def test_a_part_adjusts_stress_in_its_own_units():
    from alt import ALT_SETTINGS, ALT_VIEW, alt_example, fit_alt

    fit = fit_alt(alt_example(), ["Weibull / Exponential"])
    source = source_from_run(run_for(fit, ALT_SETTINGS, ALT_VIEW), "Weibull / Exponential")
    rows = [
        dict(Block="Hot", Duration=10.0, Duty=1.0, Stress1=70.0),
        dict(Block="Idle", Duration=30.0, Duty=0.2, Stress1=120.0),
    ]
    _, settings = prediction(source, deepcopy(rows), repetitions=2.5)
    profile = settings["profile"]
    hotter = [
        dict(Block="Hot", Duration=10.0, Duty=1.0, Stress1=80.0),
        dict(Block="Idle", Duration=30.0, Duty=0.2, Stress1=130.0),
    ]
    expected, _ = prediction(source, hotter, repetitions=2.5)
    channel = profile["channels"][0]["name"]
    change = {"profile_id": profile["id"], "adjust": {channel: {"scale": 1, "offset": 10}}}
    result = run(part("a", source, profiles=[change]), [phase("Duty cycle", 100, profile=profile)])
    assert result.reliability == pytest.approx(expected.timeline.Reliability.iloc[-1], rel=1e-9)


def test_part_profiles_resolve_against_the_library():
    from test_integration_bridge import request as life_request
    from test_subsystems import pump, system_request

    from integration_bridge import calculate_life, calculate_tool

    life = calculate_life(life_request())["run"]
    base = {"id": "orbit", "revision": 1, "name": "Orbit", "unit": "hours", "channels": []}
    orbit = {**base, "rows": [dict(Block="Sunlit", Duration=10.0, Duty=0.5)]}
    hot = {**base, "id": "hot", "name": "Hot", "rows": [dict(Block="On", Duration=10.0, Duty=1.0)]}
    hot2 = {**hot, "revision": 2, "rows": [dict(Block="On", Duration=5.0, Duty=1.0)]}

    def calculate(changes):
        pump_a = {**pump("a", life), "profiles": changes}
        req = system_request(
            life, "loop", {"id": "root", "kind": "series", "name": "Loop", "children": [pump_a]}
        )
        req["profiles"] = [orbit, hot2, hot]
        req["dependencies"]["mission"] = {"phases": [phase("Orbit", 100, profile=orbit)]}
        return calculate_tool(req)["run"]

    saved = calculate([{"profile_id": "orbit", "replace": "hot"}])
    node = saved["settings"]["tree"]["children"][0]
    # The replacement is embedded at its latest version, so the saved design keeps it.
    assert node["profiles"][0]["replace"]["revision"] == 2
    assert calculate(node["profiles"])["result"]["reliability"] == saved["result"]["reliability"]
    for changes, message in [
        ([{"profile_id": "orbit", "replace": "gone"}], "choose another profile"),
        ([{"profile_id": "orbit", "replace": "orbit"}], "choose another profile"),
        ([{"profile_id": "orbit"}], "adjust or replace"),
        ([{"profile_id": "orbit", "adjust": {"Duty": {"scale": -1, "offset": 0}}}], "at least 0"),
        ([{"profile_id": "orbit", "adjust": {"Duty": {"scale": 1}}}], "scale and an offset"),
        ([{"profile_id": "orbit", "replace": "hot"}] * 2, "at most once"),
    ]:
        with pytest.raises(ValueError, match=message):
            calculate(changes)


def test_intervals_follow_requirements_that_change_by_phase(weibull):
    """All three units through launch, then two of three: the delta method by hand."""
    from system_uncertainty import _source, survival_gradient

    tree = {
        "id": "root",
        "kind": "koon",
        "k": 2,
        "name": "Pumps",
        "children": [part(str(i), weibull) for i in range(3)],
    }
    result = run(
        moded(tree, launch=({}, {"root": {"k": 3}})),
        [phase("Launch", 100, mode="launch"), phase("Cruise", 700)],
    )
    fit = _source(tree["children"][0], "hours")
    r, g = survival_gradient(fit.family, fit.parameters, np.array([100.0, 800.0]) * fit.factor)
    early, late = r
    assert result.reliability == pytest.approx(late**3 + 3 * late**2 * (early - late), rel=1e-9)
    gradient = 3 * late**2 * g[0] + 6 * late * (early - late) * g[1]
    variance = gradient @ fit.covariance @ gradient
    assert result.uncertainty["target_standard_error"] == pytest.approx(np.sqrt(variance), rel=1e-5)
    assert result.uncertainty["groups"][0]["share_at_target"] == pytest.approx(1)
    assert {"R_lower", "R_upper"} <= set(result.curves.columns)
