"""Phased missions: modes, element states per phase and the exposure each element accumulates.

A design's **modes** describe how it is operated: each element's state (On, Warm,
Cold, Off), each block's requirement (at least K members working, as designed, or not
required in that mode) and the mode of each of its subsystems. Every
design has a Nominal mode: everything On, with the requirements drawn in the diagram. A
mission is an ordered list of phases; each phase has a duration, an optional mission
profile that repeats to fill it, and the mode the design is in.

Phases name their mode, so one mission can be evaluated for any System: a design runs in its
mode of that name, or, if it has none, in a copy of its Nominal mode under that name. A
subsystem follows the same way: in its parent's mode of a name, it runs in its own mode of
that name (or its Nominal), unless the parent's mode chooses another for it.

Each element degrades according to its state model: the operating model when On, and for
warm or cold either an estimate (a multiplier on the operating rate) or a fit to data taken
in that state. Within one state model, age accumulates as duration x rate, where rate
includes duty (On only), time-unit conversion and ALT stress acceleration. When an element
moves to a different state model, its age carries over by equal survival
(t_b = R_b^-1(R_a(t_a)), Nelson's cumulative-exposure model).

Mission success requires every phase's requirements to be met at the end of that phase.
Nothing recovers, so when every phase has the same requirements this is success at the end
of the mission, and the structural evaluator is exact. When requirements differ, the phased
decision diagram (reliability_core.decision_diagram) evaluates the conjunction exactly.
"""

import json
import math
from copy import deepcopy
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import brentq

STATES = {
    "on": "On",
    "warm": "Warm",
    "cold": "Cold",
    "off": "Off",
    "undeployed": "Un-deployed",
    "deployed": "Deployed",
}
# States that need their own model. Warm and cold elements are dormant but available to the
# requirement; Off ones are not.
MODEL_STATES = ("warm", "cold", "off")
NOMINAL = "nominal"
UNIFORM_MODES = {"all:on": "on", "all:warm": "warm", "all:cold": "cold", "all:off": "off"}
UNITS = ["hours", "days", "months", "years", "cycles", "minutes", "seconds"]
MAX_PHASES = 20
MAX_MODES = 20
MAX_PART_PROFILES = 50
NOTES = [
    "Phased mission: each element's state (On, Warm, Cold, Off) and each block's "
    "requirement are fixed within a phase by the mode the phase selects. Age carries across "
    "state changes by equal survival; state changes do not reset age.",
    "Warm, cold and off estimates scale the operating degradation rate and keep its "
    "distribution shape. A warm or cold element counts toward requirements while dormant; "
    "spares are switched in only within standby groups. An element that is Off counts as "
    "not working until it is On, Warm or Cold again.",
    "Mission success requires each phase's requirements to be met at the end of that phase; "
    "an element that fails in any phase stays failed.",
]


def _text(value, label, limit=100):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Enter a {label} of at most {limit} characters.")
    return value.strip()


def _positive(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label}: enter a finite number.")
    if value <= 0:
        raise ValueError(f"{label}: enter a value greater than zero.")
    return float(value)


def _states(value, label):
    if not isinstance(value, dict) or len(value) > 2000:
        raise ValueError(label + ": choose a state for each element.")
    for key, state in value.items():
        if not isinstance(key, str) or state not in STATES:
            raise ValueError(label + ": states are On, Warm, Cold, Off, Un-deployed or Deployed.")
    return dict(value)


def _mode_refs(value, label):
    if not isinstance(value, dict) or len(value) > 500:
        raise ValueError(label + ": choose a mode for each subsystem.")
    for key, mode in value.items():
        if not isinstance(key, str) or not isinstance(mode, str) or len(mode) > 100:
            raise ValueError(label + ": choose a mode for each subsystem.")
    return dict(value)


def _requirements(value, label):
    """Block requirements in a mode.

    {"k": n}, {"required": False}, or {"required": True} for the block as designed
    (overriding a Nominal requirement the mode would otherwise inherit).
    """
    if not isinstance(value, dict) or len(value) > 2000:
        raise ValueError(label + ": choose a requirement for each block.")
    out: dict[str, dict[str, Any]] = {}
    for key, req in value.items():
        if not isinstance(key, str) or not isinstance(req, dict) or len(req) != 1:
            raise ValueError(label + ": choose a requirement for each block.")
        if req.get("required") in (False, True):
            out[key] = {"required": req["required"]}
        elif "k" in req and type(req["k"]) is int and req["k"] >= 1:
            out[key] = {"k": req["k"]}
        else:
            raise ValueError(
                label + ": a requirement is at least K working, as designed, or not required."
            )
    return out


def validate_mission(mission):
    """A normalized copy of a mission: 1-20 phases, each with a mode and an optional profile."""
    from integration_mission import validate_profile

    if not isinstance(mission, dict) or not isinstance(mission.get("phases"), list):
        raise ValueError("Add at least one mission phase.")
    phases = mission["phases"]
    if not 1 <= len(phases) <= MAX_PHASES:
        raise ValueError(f"Use between 1 and {MAX_PHASES} mission phases.")
    ids = set()
    out = []
    for i, phase in enumerate(phases):
        label = f"Phase {i + 1}"
        if not isinstance(phase, dict) or not isinstance(phase.get("id"), str) or not phase["id"]:
            raise ValueError(label + " needs an identity.")
        if phase["id"] in ids:
            raise ValueError("Every mission phase needs a distinct identity.")
        ids.add(phase["id"])
        name = _text(phase.get("name"), "phase name")
        if phase.get("unit") not in UNITS:
            raise ValueError(name + ": choose a supported duration unit.")
        mode = phase.get("mode", NOMINAL)
        if not isinstance(mode, str) or not mode or len(mode) > 100:
            raise ValueError(name + ": choose a mode.")
        profile = phase.get("profile")
        out.append(
            {
                "id": phase["id"],
                "name": name,
                "duration": _positive(phase.get("duration"), name + " duration"),
                "unit": phase["unit"],
                "profile": validate_profile(profile) if profile is not None else None,
                "mode": mode,
            }
        )
    return {"phases": out}


def validate_modes(modes, label="Modes"):
    """A design's modes: element states, block requirements and the modes of its subsystems."""
    if modes is None:
        return []
    if not isinstance(modes, list) or len(modes) > MAX_MODES:
        raise ValueError(f"{label}: use at most {MAX_MODES} modes.")
    ids = set()
    names = set()
    out = []
    for mode in modes:
        if not isinstance(mode, dict) or not isinstance(mode.get("id"), str) or not mode["id"]:
            raise ValueError(label + ": every mode needs an identity.")
        if mode["id"] in ids or mode["id"] in UNIFORM_MODES or len(mode["id"]) > 100:
            raise ValueError(label + ": every mode needs a distinct identity.")
        ids.add(mode["id"])
        name = _text(mode.get("name"), "mode name")
        # Phases and parent modes find modes by name, so names are distinct and only Nominal is Nominal.
        key = _name_key(name)
        if key in names or (key == NOMINAL) != (mode["id"] == NOMINAL):
            raise ValueError(f"{label}: use a distinct name for each mode ({name}).")
        names.add(key)
        out.append(
            {
                "id": mode["id"],
                "name": name,
                "states": _states(mode.get("states", {}), name),
                "requirements": _requirements(mode.get("requirements", {}), name),
                "modes": _mode_refs(mode.get("modes", {}), name),
            }
        )
    return out


EMPTY_MODE: dict[str, Any] = {
    "id": NOMINAL,
    "name": "Nominal",
    "states": {},
    "requirements": {},
    "modes": {},
}


def _name_key(name):
    return " ".join(str(name).split()).casefold()


def find_mode(design, mode_ref, label, by_name=True):
    """A design's mode by ID or, when `by_name`, by name. Nominal always exists.

    A requirement a mode leaves unset is the Nominal mode's. States left unset are On. A name the
    design has no mode for is its Nominal mode under that name, so subsystems can follow it.
    A subsystem mode a parent chose by ID must be in the subsystem's design.
    """
    modes = design.get("modes") or []
    nominal = next((m for m in modes if m["id"] == NOMINAL), None)
    nominal = {**EMPTY_MODE, **nominal} if nominal else EMPTY_MODE
    if mode_ref == NOMINAL or (by_name and _name_key(mode_ref) == NOMINAL):
        return nominal
    mode = next((m for m in modes if m["id"] == mode_ref), None)
    if not mode and by_name:
        mode = next((m for m in modes if _name_key(m["name"]) == _name_key(mode_ref)), None)
        if not mode:
            return {**nominal, "id": "named:" + mode_ref, "name": mode_ref}
    if not mode:
        raise ValueError(f"{label}: the mode chosen for {design['name']} is not in its design.")
    return {
        **EMPTY_MODE,
        **mode,
        "requirements": {**nominal["requirements"], **mode.get("requirements", {})},
    }


def _apply(node, req):
    """A copy of `node` (without children) with a mode's requirement applied."""
    out = {k: v for k, v in node.items() if k != "children"}
    if not req:
        return out
    if req.get("required") is False:
        out["required"] = False
        return out
    if req.get("required") is True:
        return out
    if node["kind"] in ("part", "standby"):
        raise ValueError(
            f"{node['name']}: only a series, parallel or K of N group can have a working-count "
            "requirement."
        )
    n = len(node.get("children", []))
    k = req["k"]
    if not 1 <= k <= n:
        raise ValueError(f"{node['name']}: K must be between 1 and the number of members.")
    out["kind"] = "series" if k == n else "parallel" if k == 1 else "koon"
    out["k"] = k
    return out


def _activity(node, states):
    """Whether a block is working ("on"), dormant ("dormant", every element Warm or Cold) or
    neither in a mode; Off, deployment and mixed blocks are neither."""
    if node["kind"] == "part":
        return {"on": "on", "warm": "dormant", "cold": "dormant"}.get(states.get(node["id"], ""))
    if node["kind"] == "standby":
        return _activity(node["children"][0], states)
    found = {
        _activity(child, states)
        for child in node.get("children", [])
        if child.get("required") is not False and not child.get("off")
    } - {None}
    return found.pop() if len(found) == 1 else None


def _check_spares(group, states):
    """Active redundancy cannot hold a dormant spare beside working members: nothing switches
    it in, so it would count as working while it ages at its dormant rate."""
    members = [
        (child, _activity(child, states))
        for child in group["children"]
        if child.get("required") is not False and not child.get("off")
    ]
    dormant = [child for child, activity in members if activity == "dormant"]
    if dormant and any(activity == "on" for _, activity in members):
        spare = dormant[0]
        state = STATES[states[spare["id"]]] if spare["kind"] == "part" else "dormant"
        raise ValueError(
            f"{group['name']}: {spare['name']} is {state} beside working members, but a "
            "parallel group does not switch spares in. Use a standby group."
        )


def phase_logic(tree, mode_id, label):
    """Every leaf's state and the design with each block's requirement, in one mode.

    The mode is the design's own; a subsystem runs in the mode its parent's mode chooses for it,
    else in its own mode of the same name (its Nominal when it has none), or every element in
    one state with its Nominal requirements.
    Uniform states reach nested subsystems, which also keep their Nominal requirements.
    A requirement the parent sets on a subsystem block takes precedence over the subsystem's.
    """
    states = {}

    def visit(node, mode, uniform):
        req = mode["requirements"].get(node["id"])
        out = _apply(node, req)
        if node["kind"] == "part":
            if node.get("deployment"):
                # Whole-design states do not deploy anything; items stay as their modes say.
                state = mode["states"].get(node["id"], "undeployed")
                if state not in ("undeployed", "deployed"):
                    raise ValueError(
                        f"{node['name']}: a deployment item is Un-deployed or Deployed."
                    )
                if state == "deployed":
                    # Deployed: no longer considered.
                    out["required"] = False
            else:
                state = uniform or mode["states"].get(node["id"], "on")
                if state in ("undeployed", "deployed"):
                    raise ValueError(
                        f"{node['name']}: only a deployment item can be {STATES[state]}."
                    )
                if state == "off":
                    # Off: aging by its off model, but not available to any requirement.
                    out["off"] = True
            states[node["id"]] = state
            return out
        inner = (mode, uniform)
        if node.get("subsystem") and node is not tree:
            choice = mode["modes"].get(node["id"])
            if uniform or choice in UNIFORM_MODES:
                # Every element in one state, with the subsystem's Nominal requirements.
                inner = (find_mode(node, NOMINAL, label), uniform or UNIFORM_MODES[choice])
            elif choice:
                inner = (find_mode(node, choice, label, by_name=False), None)
            else:
                inner = (find_mode(node, mode["name"], label), None)
            if not req:
                out = _apply(node, inner[0]["requirements"].get(node["id"]))
        out["children"] = [visit(child, *inner) for child in node.get("children", [])]
        if out["kind"] in ("parallel", "koon"):
            _check_spares(out, states)
        if node["kind"] == "standby" and states[node["children"][0]["id"]] == "off":
            # The active unit is Off, so the group cannot meet a requirement in this mode.
            out["off"] = True
        return out

    effective = visit(tree, find_mode(tree, mode_id, label), None)
    return states, effective


def logic_signature(node):
    """What a block's success depends on in one phase: its subtree's requirements.

    A standby group is one element; how its members wait does not change the logic.
    """

    def nodes(n):
        yield n
        if n["kind"] != "standby":
            for child in n.get("children", []):
                yield from nodes(child)

    return json.dumps(
        [
            [n["id"], n["kind"], n.get("k"), n.get("off", False), n.get("required", True)]
            for n in nodes(node)
        ],
        sort_keys=True,
    )


def _alt_log_life(source, rows):
    """Log characteristic life at the pinned use conditions and at each profile block."""
    from alt import DUAL_MODELS, stress_values
    from mission_workspace import channels
    from snapshots import unpack

    model = unpack(source["payload"]).fits[source["model"]]
    cs = channels(source)[: 2 if source["model"] in DUAL_MODELS else 1]

    def log_life(stress):
        stress = np.column_stack([stress_values(stress[:, i], c["unit"]) for i, c in enumerate(cs)])
        return np.asarray(model.loglife(stress if len(cs) > 1 else stress[:, 0])[0], dtype=float)

    view = source["view"]
    use = np.array([[float(view["use_stress" + ("" if i == 0 else "2")]) for i in range(len(cs))]])
    blocks = np.array([[float(row["Stress" + str(i + 1)]) for i in range(len(cs))] for row in rows])
    return float(log_life(use)[0]), log_life(blocks)


def _profile_blocks(phase, unit, source, name):
    """One profile cycle as (durations in system units, duty, mapped stress rows)."""
    from mission_workspace import mapped_rows, number, time_factor

    profile = phase["profile"]
    if not profile:
        return np.array([1.0]), np.array([1.0]), None
    try:
        rows = mapped_rows(profile, source)
    except ValueError as exc:
        raise ValueError(f"{name} in {phase['name']}: {exc}") from None
    if not rows or len(rows) > 500:
        raise ValueError(f"{phase['name']}: use between 1 and 500 profile blocks.")
    try:
        scale = time_factor(profile["unit"], unit)
    except ValueError:
        raise ValueError(
            f"{phase['name']}: cannot convert the profile's {profile['unit']} to {unit}."
        ) from None
    durations = np.array(
        [number(r.get("Duration"), f"Block {i + 1} duration", 1e-12) for i, r in enumerate(rows)]
    )
    duties = np.array(
        [number(r.get("Duty", 1.0), f"Block {i + 1} duty", 0.0, 1.0) for i, r in enumerate(rows)]
    )
    return durations * scale, duties, rows


def _finite(value, label, low=-math.inf):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(label + " must be a number.")
    if value < low:
        raise ValueError(f"{label} must be at least {low:g}.")
    return float(value)


def adjusted_profile(profile, adjust, name):
    """A profile with each named column scaled then offset; duty stays within 0 to 1.

    `adjust` maps "Duty" or a stress channel's name to {scale, offset}, in that column's units.
    """
    out = deepcopy(profile)
    columns = {"duty": "Duty"}
    for i, channel in enumerate(profile.get("channels", [])):
        columns[channel["name"].casefold()] = "Stress" + str(i + 1)
    for key, change in adjust.items():
        column = columns.get(key.casefold())
        if not column:
            raise ValueError(f"{name}: {profile['name']} has no {key} column to adjust.")
        for row in out["rows"]:
            value = row.get(column, 1.0 if column == "Duty" else None)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            value = value * change["scale"] + change["offset"]
            row[column] = min(1.0, max(0.0, value)) if column == "Duty" else value
    return out


def element_profile(node, profile):
    """The profile an element runs in a phase: the phase's own, or its Part's adjustment or replacement of it."""
    if not profile:
        return profile
    for entry in node.get("profiles") or []:
        if entry["profile_id"] == profile["id"]:
            if "replace" in entry:
                return entry["replace"]
            return adjusted_profile(profile, entry["adjust"], node["name"])
    return profile


def resolved_profiles(node, library):
    """A Part's profile overrides for one element, checked, with replacements embedded.

    Each entry names a library profile and either `adjust`s it (scale and offset per column)
    or `replace`s it with another library profile, embedded at its latest version. A saved
    design's embedded replacement is kept as saved.
    """
    from integration_mission import validate_profile

    entries = node.get("profiles")
    if not entries:
        return None
    name = node.get("name", "Element")
    if not isinstance(entries, list) or len(entries) > MAX_PART_PROFILES:
        raise ValueError(f"{name}: use at most {MAX_PART_PROFILES} profile changes.")
    latest = {}
    for version in library or []:
        if isinstance(version, dict) and version.get("revision", 0) > latest.get(
            version.get("id"), {}
        ).get("revision", 0):
            latest[version["id"]] = version
    out, seen = [], set()
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("profile_id"), str):
            raise ValueError(name + ": choose the profile each change applies to.")
        pid = entry["profile_id"]
        if pid in seen:
            raise ValueError(name + ": change each profile at most once.")
        seen.add(pid)
        if set(entry) - {"profile_id", "adjust", "replace"} or ("adjust" in entry) == (
            "replace" in entry
        ):
            raise ValueError(name + ": adjust or replace each profile.")
        replace = entry.get("replace")
        if isinstance(replace, dict):
            out.append({"profile_id": pid, "replace": validate_profile(replace)})
        elif "replace" in entry:
            if replace == pid or replace not in latest:
                raise ValueError(
                    name + ": choose another profile from the library as the replacement."
                )
            out.append({"profile_id": pid, "replace": validate_profile(latest[replace])})
        else:
            adjust = entry["adjust"]
            if not isinstance(adjust, dict) or len(adjust) > 13:
                raise ValueError(name + ": adjust at most the duty and 12 stress columns.")
            checked = {}
            for key, change in adjust.items():
                if (
                    not isinstance(key, str)
                    or not key.strip()
                    or len(key) > 80
                    or not isinstance(change, dict)
                    or set(change) != {"scale", "offset"}
                ):
                    raise ValueError(name + ": give each adjusted column a scale and an offset.")
                checked[key] = {
                    "scale": _finite(change["scale"], f"{name} {key} scale", 0.0),
                    "offset": _finite(change["offset"], f"{name} {key} offset"),
                }
            out.append({"profile_id": pid, "adjust": checked})
    return out


class Base:
    """A distribution in which an element's age is measured, with its acceleration law."""

    def __init__(self, key, label, source, unit):
        from mission_workspace import time_factor
        from system_reliability import distribution

        self.key, self.label, self.source = key, label, source
        self.dist = distribution(source)
        try:
            self.factor = time_factor(unit, source["unit"])
        except ValueError:
            raise ValueError(
                f"{label}: cannot convert {unit} to {source['unit']}. Choose a compatible system time unit."
            ) from None

    def rates(self, phase, unit, name, duty_applies, multiplier):
        """Age per system time unit in each block of the phase's profile cycle."""
        lengths, duties, rows = _profile_blocks(phase, unit, self.source, name)
        rate = self.factor * multiplier * (duties if duty_applies else np.ones_like(duties))
        if self.source["kind"] == "alt" and rows:
            use, blocks = _alt_log_life(self.source, rows)
            rate = rate * np.exp(use - blocks)
        return lengths, rate

    def survival(self, age):
        from analysis import distribution_values

        age = np.asarray(age, dtype=float)
        # The library evaluates flat arrays; any shape is evaluated element by element.
        flat = np.where(np.isinf(age), 0, age).ravel()
        with np.errstate(all="ignore"):
            r = np.asarray(distribution_values(self.dist, flat, "SF")).reshape(age.shape)
            f = np.asarray(distribution_values(self.dist, flat, "PDF")).reshape(age.shape)
        return np.where(np.isinf(age), 0.0, r), np.where(np.isinf(age), 0.0, f)

    def ages_for(self, survival):
        """Vectorized `age_for`: the age with each survival probability."""
        s = np.asarray(survival, dtype=float)
        out = np.where(s <= 0, math.inf, 0.0)
        todo = (s > 0) & (s < 1)
        if not todo.any():
            return out
        target = s[todo]
        lo, hi = np.zeros_like(target), np.ones_like(target)
        while True:
            high = (self.survival(hi)[0] > target) & np.isfinite(hi)
            if not high.any():
                break
            lo = np.where(high, hi, lo)
            hi = np.where(high, hi * 2, hi)
            hi[hi > 1e300] = math.inf
        finite = np.isfinite(hi)
        for _ in range(200):
            mid = np.where(finite, (lo + hi) / 2, lo)
            above = self.survival(mid)[0] > target
            lo = np.where(above, mid, lo)
            hi = np.where(above, hi, mid)
        out[todo] = np.where(finite, (lo + hi) / 2, math.inf)
        return out

    def age_for(self, survival):
        """The age with this survival probability (equal-survival transfer)."""
        if survival >= 1:
            return 0.0
        if survival <= 0:
            return math.inf

        def gap(a):
            return float(self.survival(np.array([a]))[0][0]) - survival

        hi = 1.0
        while gap(hi) > 0:
            hi *= 2
            if hi > 1e300:
                return math.inf
        return brentq(gap, 0.0, hi, xtol=1e-300, rtol=1e-13, maxiter=500)


class Segment:
    """One phase of one element: its base, starting age and a repeating rate profile."""

    def __init__(self, start, end, base, age0, lengths, rates):
        self.start, self.end, self.base, self.age0 = start, end, base, age0
        self.lengths, self.rates = lengths, rates
        self.ends = np.cumsum(lengths)
        self.starts = self.ends - lengths
        self.exposure = np.r_[0.0, np.cumsum(lengths * rates)[:-1]]
        self.cycle = float(self.ends[-1])
        self.per_cycle = float(np.sum(lengths * rates))

    def age(self, local):
        local = np.maximum(np.asarray(local, dtype=float), 0.0)
        cycles = np.floor(local / self.cycle)
        rest = local - cycles * self.cycle
        k = np.minimum(np.searchsorted(self.ends, rest, side="right"), len(self.ends) - 1)
        return (
            self.age0
            + cycles * self.per_cycle
            + self.exposure[k]
            + (rest - self.starts[k]) * self.rates[k],
            self.rates[k],
        )


def state_model(node, state):
    """(base key, label, source, multiplier) for an element in a state."""
    name = node["name"]
    if state == "on":
        return "operating", "Operating model", node["source"], 1.0
    models = node.get("state_models") or {}
    chosen = models.get(state)
    if not chosen:
        label = STATES[state].lower()
        raise ValueError(
            f"{name}: set {'an' if label[0] in 'aeiou' else 'a'} {label} model (an estimate or "
            f"an analysis of {label} data) before using that state."
        )
    if "estimate" in chosen:
        m = chosen["estimate"]
        return "operating", f"{STATES[state]} estimate × {m:g}", node["source"], m
    source = chosen["source"]
    return state, f"{STATES[state]} fit · {source['model']}", source, 1.0


class PhasedLeaf:
    """Survival and density of one element through the mission, as a function of system time."""

    def __init__(self, node, unit, phases, bounds, states):
        self.segments = []
        self.labels = []
        bases = {}
        age = 0.0
        previous = None
        for phase, (start, end), state in zip(phases, bounds, states, strict=True):
            key, label, source, multiplier = state_model(node, state)
            if key not in bases:
                bases[key] = Base(key, node["name"], source, unit)
            base = bases[key]
            if previous is not None and previous.key != base.key:
                survival = float(previous.survival(np.array([age]))[0][0])
                age = base.age_for(survival)
            own = {**phase, "profile": element_profile(node, phase["profile"])}
            lengths, rates = base.rates(own, unit, node["name"], state == "on", multiplier)
            segment = Segment(start, end, base, age, lengths, rates)
            self.segments.append(segment)
            self.labels.append(label)
            age = float(segment.age(end - start)[0])
            previous = base
        self.ends = np.array([s.end for s in self.segments])

    def __call__(self, t):
        t = np.asarray(t, dtype=float)
        r = np.ones_like(t)
        f = np.zeros_like(t)
        index = np.minimum(np.searchsorted(self.ends, t, side="right"), len(self.segments) - 1)
        for i, segment in enumerate(self.segments):
            mask = index == i
            if not mask.any():
                continue
            age, rate = segment.age(t[mask] - segment.start)
            sr, sf = segment.base.survival(age)
            r[mask] = sr
            f[mask] = sf * rate
        return r, f

    def age_at(self, i, t):
        return float(self.segments[i].age(np.array([t - self.segments[i].start]))[0][0])


def phase_bounds(phases, unit):
    from mission_workspace import time_factor

    bounds = []
    start = 0.0
    for phase in phases:
        try:
            length = phase["duration"] * time_factor(phase["unit"], unit)
        except ValueError:
            raise ValueError(
                f"{phase['name']}: cannot convert {phase['unit']} to {unit}."
            ) from None
        bounds.append((start, start + length))
        start += length
    return bounds


def evaluators(tree, unit, mission):
    """Phased leaf evaluators, plus each phase's mode: leaf states and requirements."""
    from system_reliability import validate

    phases = mission["phases"]
    bounds = phase_bounds(phases, unit)
    logic = []
    for phase in phases:
        states, effective = phase_logic(tree, phase["mode"], phase["name"])
        try:
            validate(effective)
        except ValueError as exc:
            raise ValueError(f"{phase['name']}: {exc}") from None
        mode = find_mode(tree, phase["mode"], phase["name"])
        logic.append({"states": states, "tree": effective, "mode": mode["name"]})
    leaves = element_leaves(tree, unit, phases, bounds, [entry["states"] for entry in logic])
    return leaves, bounds, logic


def element_leaves(tree, unit, phases, bounds, states, extend=False, only=None):
    """Survival evaluators for each element: a part, a deployment item or a standby group.

    `states` holds each phase's element states. With `extend`, a standby group recalculates
    over a longer span when asked beyond it (constant operation). `only` limits the
    evaluators built to those element IDs.
    """
    from system_reliability import elements
    from system_standby import DeployLeaf, StandbyLeaf

    leaves: dict[str, Any] = {}
    for node in elements(tree):
        if only is not None and node["id"] not in only:
            continue
        if node["kind"] == "standby":
            leaves[node["id"]] = StandbyLeaf(node, unit, phases, bounds, states, extend)
            continue
        own = [entry[node["id"]] for entry in states]
        if node.get("deployment"):
            leaves[node["id"]] = DeployLeaf(node, unit, phases, bounds, own)
        else:
            leaves[node["id"]] = PhasedLeaf(node, unit, phases, bounds, own)
    return leaves


class PhasedSystem:
    """Exact mission reliability when requirements differ between phases.

    Success through time t, in phase J, is every earlier phase's requirement met at its end
    and phase J's requirement met at t. Each block's phase function is compiled into a shared
    decision diagram over "element working at the end of phase j" variables.
    """

    def __init__(self, logic, leaves, bounds):
        from reliability_core.decision_diagram import Diagram
        from system_reliability import elements, walk

        self.logic, self.leaves, self.bounds = logic, leaves, bounds
        self.ends = np.array([end for _, end in bounds])
        self.nodes = [{n["id"]: n for n in walk(entry["tree"])} for entry in logic]
        self.elements = {n["id"]: i for i, n in enumerate(elements(logic[0]["tree"]))}
        self.diagram = Diagram(len(logic))
        self._phase, self._mission, self._signature = {}, {}, {}
        self._rows: dict = {}
        ends = self.ends
        self.at_ends = {key: leaf(ends)[0] for key, leaf in leaves.items()}

    def with_leaves(self, changes):
        """The same diagram with some element evaluators replaced, e.g. for sensitivities."""
        from copy import copy

        other = copy(self)
        other.leaves = {**self.leaves, **changes}
        other.at_ends = {**self.at_ends, **{k: leaf(self.ends)[0] for k, leaf in changes.items()}}
        other._rows = {}
        return other

    def signature(self, node_id, j):
        key = (node_id, j)
        if key not in self._signature:
            self._signature[key] = logic_signature(self.nodes[j][node_id])
        return self._signature[key]

    def phase(self, node_id, j):
        """The block's requirement met at the end of phase j."""
        key = (node_id, j)
        if key in self._phase:
            return self._phase[key]
        d, node = self.diagram, self.nodes[j][node_id]
        if node.get("required") is False:
            result = 1
        elif node.get("off"):
            result = 0
        elif node["kind"] in ("part", "standby"):
            result = d.working(self.elements[node_id], j)
        else:
            children = [self.phase(c["id"], j) for c in node["children"]]
            k = (
                len(children)
                if node["kind"] == "series"
                else 1
                if node["kind"] == "parallel"
                else node["k"]
            )
            result = d.at_least(k, children)
        self._phase[key] = result
        return result

    def mission(self, node_id, last):
        """Requirements met at the end of every phase up to `last`.

        A phase followed by one with the same requirements is implied by it, since nothing recovers.
        """
        key = (node_id, last)
        if key not in self._mission:
            kept = [
                j
                for j in range(last + 1)
                if j == last or self.signature(node_id, j) != self.signature(node_id, j + 1)
            ]
            self._mission[key] = self.diagram.all([self.phase(node_id, j) for j in kept])
        return self._mission[key]

    def probability(self, node_id, last, t, fixed=None):
        """P(success through time(s) t), all within phase `last`.

        Elements in `fixed` are held working (1) or failed (0) throughout, by element ID.
        """
        t = np.atleast_1d(np.asarray(t, dtype=float))
        cache = (last, t.tobytes())
        if cache not in self._rows:
            survival: list[list[np.ndarray]] = [[] for _ in self.elements]
            for key, index in self.elements.items():
                rows = [np.full(t.shape, self.at_ends[key][j]) for j in range(last)]
                rows.append(self.leaves[key](t)[0])
                survival[index] = rows
            if len(self._rows) > 64:
                self._rows.clear()
            self._rows[cache] = survival
        survival = list(self._rows[cache])
        for key, value in (fixed or {}).items():
            survival[self.elements[key]] = [np.full(t.shape, value)] * (last + 1)
        return self.diagram.probability(self.mission(node_id, last), survival)

    def reliability(self, times, node_id=None, fixed=None):
        node_id = node_id or self.logic[0]["tree"]["id"]
        times = np.asarray(times, dtype=float)
        phase = np.minimum(np.searchsorted(self.ends, times, side="left"), len(self.ends) - 1)
        out = np.ones_like(times)
        for j in np.unique(phase):
            mask = phase == j
            out[mask] = self.probability(node_id, int(j), times[mask], fixed)
        return out


def requirement_label(node):
    """A block's requirement in words, for phase-by-phase calculation trails."""
    from system_reliability import gate

    return "Not required" if node.get("required") is False else gate(node)


def calculate_phased(tree, settings, mission, leaves, bounds, logic, assumptions):
    """Results for a mission whose requirements change between phases."""
    from types import SimpleNamespace

    from system_reliability import source_label, walk

    unit = settings["unit"]
    confidence = float(settings.get("confidence", 95)) / 100
    system = PhasedSystem(logic, leaves, bounds)
    end = bounds[-1][1]
    ends = [b for _, b in bounds]
    times = np.unique(
        np.r_[np.linspace(end / 240, end, 240), np.geomspace(end * 1e-6, end, 40), ends]
    )
    r = system.reliability(times)
    # Density from the survival curve within each phase; requirement changes are steps.
    f = np.zeros_like(r)
    phase = np.minimum(np.searchsorted(system.ends, times, side="left"), len(ends) - 1)
    for j in np.unique(phase):
        mask = np.flatnonzero(phase == j)
        if len(mask) > 1:
            f[mask] = np.maximum(-np.gradient(r[mask], times[mask]), 0)
    with np.errstate(all="ignore"):
        h = np.divide(f, r, out=np.full_like(r, np.nan), where=r > 0)
        H = -np.log(r)
    curves = pd.DataFrame({"Time": times, "R": r, "F": 1 - r, "f": f, "h": h, "H": H})
    from mission_workspace import time_factor

    if unit != "cycles":
        curves["FIT"] = h / time_factor(unit, "hours") * 1e9
    nodes = list(walk(tree))
    symbols = {n["id"]: i + 1 for i, n in enumerate(nodes)}
    rows = []
    for node in nodes:
        # Standby members are evaluated with their group.
        value = (
            float(system.probability(node["id"], len(ends) - 1, [end])[0])
            if node["id"] in system.elements or node["kind"] not in ("part", "standby")
            else None
        )
        rule = " · ".join(
            f"{phase['name']}: {requirement_label(system.nodes[j][node['id']])}"
            for j, phase in enumerate(mission["phases"])
        )
        rows.append(
            {
                "Block": node["name"],
                "Symbol": "R" + str(symbols[node["id"]]),
                "Rule": rule,
                "Inputs": ", ".join(
                    f"R{symbols[c['id']]}"
                    for c in node.get("children", [])
                    if node["kind"] != "standby"
                )
                or source_label(node),
                "Reliability": value,
                "Failure probability": None if value is None else 1 - value,
                "Equation": rf"R_{{{symbols[node['id']]}}} = P\left(\bigwedge_j \phi_j(T_j)\right)",
            }
        )
    quantiles = []
    for q in [0.1, 0.5, 0.9]:
        if r[-1] > 1 - q:
            continue
        try:
            life = brentq(
                lambda t, q=q: float(system.reliability([t])[0]) - (1 - q), 0, end, xtol=1e-9 * end
            )
            quantiles.append({"Failed fraction": q, "Life": life})
        except ValueError:
            pass
    restricted = float(np.trapezoid(r, times) + times[0])
    result = SimpleNamespace(
        workspace="system",
        unit=unit,
        confidence=confidence,
        tree=deepcopy(tree),
        curves=curves,
        comparison=pd.DataFrame(rows),
        quantiles=pd.DataFrame(quantiles),
        target=end,
        reliability=float(r[-1]),
        density=float(f[-1]),
        horizon=end,
        restricted_mean=restricted,
        notices=[assumptions[0], *NOTES],
        phased_logic=True,
    )
    return result, system


def tables(mission, leaves, bounds, logic, through):
    """Phase results and each element's state, model and survival by phase.

    `through(times)` is the probability of success through each time (every earlier phase's
    requirements met at its end, and the current phase's at that time).
    """
    from system_reliability import elements

    tree = logic[0]["tree"]
    ends = np.array([end for _, end in bounds])
    system = through(ends)
    phase_rows = []
    before = 1.0
    for phase, entry, (start, end), r in zip(mission["phases"], logic, bounds, system, strict=True):
        phase_rows.append(
            {
                "Phase": phase["name"],
                "Mode": entry["mode"],
                "Start": start,
                "End": end,
                "Profile": phase["profile"]["name"] if phase["profile"] else "Constant, duty 1",
                "Reliability at phase end": float(r),
                "Conditional phase reliability": float(r / before) if before > 0 else None,
            }
        )
        before = float(r)
    element_rows = []
    for node in elements(tree):
        leaf = leaves[node["id"]]
        r = leaf(np.r_[0.0, ends])[0]
        standby = node["kind"] == "standby"
        # A standby group's state is its active unit's.
        state_of = node["children"][0]["id"] if standby else node["id"]
        for i, phase in enumerate(mission["phases"]):
            aged = not standby and getattr(leaf, "segments", None) is not None
            element_rows.append(
                {
                    "Element": node["name"],
                    "Element ID": node["id"],
                    "Phase": phase["name"],
                    "State": STATES[logic[i]["states"][state_of]],
                    "Required": _required(logic[i]["tree"], node["id"]),
                    "Model": leaf.labels[i],
                    "Profile": "—" if standby else _profile_label(node, phase["profile"]),
                    "Age at phase end": leaf.age_at(i, bounds[i][1])
                    if aged or node.get("deployment")
                    else None,
                    "Age unit": leaf.segments[i].base.source["unit"]
                    if aged
                    else (node["source"]["unit"] if node.get("source") and not standby else ""),
                    "Working at phase end": float(r[i + 1]),
                    "Failure probability in phase": float(r[i] - r[i + 1]),
                }
            )
    return pd.DataFrame(phase_rows), pd.DataFrame(element_rows)


def _profile_label(node, profile):
    """The profile an element ran in a phase, named with how its Part changed it."""
    if not profile:
        return "Constant, duty 1"
    for entry in node.get("profiles") or []:
        if entry["profile_id"] == profile["id"]:
            return (
                entry["replace"]["name"] if "replace" in entry else profile["name"] + " · adjusted"
            )
    return profile["name"]


def _required(tree, node_id):
    """Whether a block and every block above it are required in a phase."""

    def visit(node, required):
        required = required and node.get("required") is not False
        if node["id"] == node_id:
            return required
        for child in node.get("children", []):
            found = visit(child, required)
            if found is not None:
                return found
        return None

    return bool(visit(tree, True))


def resolved_state_models(node, owner_id, sources, source_from_run):
    """Pinned warm, cold and off models for one element, checked against their owner.

    Each is an estimate (a multiplier in [0, 1] on the operating rate, with its basis) or a
    `reference` to a Life Data or ALT fit owned by the same item, from an analysis marked with
    that condition (sources carry `condition` from their analysis).
    """
    models = node.get("state_models")
    if not models:
        return None
    if not isinstance(models, dict) or set(models) - set(MODEL_STATES):
        raise ValueError(node.get("name", "Element") + ": unsupported state models.")
    out = {}
    for state, value in models.items():
        label = f"{node.get('name', 'Element')} {state} model"
        if not isinstance(value, dict):
            raise ValueError(label + ": choose an estimate or a fitted model.")
        if "estimate" in value:
            m = value["estimate"]
            if isinstance(m, bool) or not isinstance(m, (int, float)) or not 0 <= m <= 1:
                raise ValueError(label + ": the estimate must be between 0 and 1.")
            basis = value.get("basis", "")
            if not isinstance(basis, str) or len(basis) > 500:
                raise ValueError(label + ": keep the basis within 500 characters.")
            out[state] = {"estimate": float(m), "basis": basis}
            continue
        ref = value.get("reference") or {}
        if not ref and isinstance(value.get("source"), dict):
            # A saved design's resolved model: rebuilt from its run, never trusted as sent.
            ref = {key: value["source"].get(key) for key in ("run_id", "model")}
        run = sources.get(ref.get("run_id"))
        if (
            not run
            or run["owner"]["id"] != owner_id
            or run.get("workspace", "life") not in {"life", "alt"}
        ):
            raise ValueError(label + ": the fit must be a Life Data or ALT result of this item.")
        if run.get("condition", "operating") != state:
            raise ValueError(label + f": choose an analysis marked as {state} data.")
        out[state] = {"source": source_from_run(run, ref.get("model"))}
    return deepcopy(out)
