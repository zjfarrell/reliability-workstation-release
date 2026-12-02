"""Standby groups, deployment items and the demand reliabilities they need.

A **standby group** has one active unit and ordered spares. When the active unit fails, the
switch brings in the first spare that has not failed while waiting, succeeding with one fixed
probability per switchover; a failed switchover fails the group and is not retried. Each unit
ages in its waiting state (its own state in the phase's mode: On for hot standby, Warm, Cold
or Off) until it is switched in, then in the active state (the first member's state in that
phase's mode). Age carries across every change by equal survival, as for single elements.

The group enters the mission as one element whose survival is

    R_G(t) = sum_i P(unit i is active and working at t),

built in activation order. Unit 0 is active from the start. Unit j becomes active at u with
mass  sum_{i<j} P(active unit i fails at u) * p_switch * prod_{i<m<j}(1 - W_m(u)) * W_j(u),
where W is survival while waiting; it then survives from u by its active track. Masses are
summed over a time grid aligned to the phase boundaries (failure masses are exact survival
differences; activation times are interval midpoints), solved twice with the grid doubled, and
the difference is reported as the quadrature error estimate.

A **deployment item** is stored (Un-deployed) until the end of its last Un-deployed phase,
when it must operate once: P(deploys) = p_deploy * R_storage(T_d). While stored it ages by its
Off model if it has a lifetime model; after deploying it is Deployed and no longer counted.

A **demand reliability** is a stated probability with its basis, or a pass/fail test whose
exact (Clopper-Pearson) one-sided lower confidence bound is used, since a test without
failures would otherwise claim certainty.
"""

import math
from itertools import pairwise

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.stats import beta

MAX_MEMBERS = 4
GRID = 300


def validate_demand(source, label):
    """A normalized demand reliability with the probability the calculation uses."""
    if not isinstance(source, dict):
        raise ValueError(label + ": enter a probability of success or a pass/fail test result.")
    if source.get("kind") == "specified":
        value = source.get("value")
        basis = source.get("basis", "")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
            raise ValueError(label + ": enter a probability of success above 0 and at most 1.")
        if not isinstance(basis, str) or len(basis) > 500:
            raise ValueError(label + ": keep the basis within 500 characters.")
        return {"kind": "specified", "value": float(value), "basis": basis}
    if source.get("kind") == "test":
        trials, failures = source.get("trials"), source.get("failures")
        confidence = source.get("confidence")
        if type(trials) is not int or trials < 0:
            raise ValueError(f"{label}: enter a whole number of trials.")
        if type(failures) is not int or failures < 0:
            raise ValueError(f"{label}: enter a whole number of failures.")
        if not 1 <= trials <= 10_000_000 or failures > trials:
            raise ValueError(label + ": enter at least one trial and no more failures than trials.")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            raise ValueError(label + ": enter a confidence level.")
        if not 50 <= confidence < 100:
            raise ValueError(label + ": choose a confidence of at least 50% and below 100%.")
        successes = trials - failures
        lower = (
            0.0
            if successes == 0
            else float(beta.ppf(1 - confidence / 100, successes, failures + 1))
        )
        if lower <= 0:
            raise ValueError(label + ": the test's lower bound is zero; it cannot support success.")
        return {
            "kind": "test",
            "trials": trials,
            "failures": failures,
            "confidence": float(confidence),
            "value": lower,
            "estimate": successes / trials,
        }
    raise ValueError(label + ": enter a probability of success or a pass/fail test result.")


def demand_label(source):
    if source["kind"] == "specified":
        return f"{source['value']:.6g} stated"
    return (
        f"{source['value']:.6g} ({source['confidence']:g}% lower bound, "
        f"{source['trials'] - source['failures']} of {source['trials']} passed)"
    )


def validate_standby(node):
    """Members are 2-4 single elements; the switch has a demand reliability."""
    members = node.get("children", [])
    if not 2 <= len(members) <= MAX_MEMBERS:
        raise ValueError(f"{node['name']}: a standby group has one active unit and 1 to 3 spares.")
    for member in members:
        if member.get("kind") != "part" or member.get("deployment"):
            raise ValueError(
                f"{node['name']}: standby members must be parts or subsystems used as models."
            )
    node["switch"] = validate_demand(node.get("switch"), node["name"] + " switch")


class Track:
    """An element's exposure through the phases in one state per phase, from any start."""

    def __init__(self, node, unit, phases, bounds, states):
        from system_mission import Base, Segment, element_profile, state_model

        self.segments, self.labels = [], []
        bases = {}
        for phase, (start, end), state in zip(phases, bounds, states, strict=True):
            key, label, source, multiplier = state_model(node, state)
            if key not in bases:
                bases[key] = Base(key, node["name"], source, unit)
            base = bases[key]
            own = {**phase, "profile": element_profile(node, phase["profile"])}
            lengths, rates = base.rates(own, unit, node["name"], state == "on", multiplier)
            self.segments.append(Segment(start, end, base, 0.0, lengths, rates))
            self.labels.append(label)
        self.ends = np.array([s.end for s in self.segments])

    def phase_of(self, t):
        """The phase each time falls in; a boundary belongs to the phase it starts."""
        return np.minimum(
            np.searchsorted(self.ends, np.asarray(t, dtype=float), side="right"),
            len(self.segments) - 1,
        )

    def run(self, starts, survival, times, ages=None, keys=None):
        """Survival, density and age at `times`, one row per start.

        Each row starts at `starts[i]` with survival `survival[i]`, and, when `keys[i]` is the
        base of the phase it starts in, age `ages[i]` in that base (otherwise the age is found
        by equal survival). Before its start a row keeps its starting survival.
        """
        starts = np.asarray(starts, dtype=float)
        s0 = np.asarray(survival, dtype=float)
        times = np.asarray(times, dtype=float)
        rows = len(starts)
        out_s = np.repeat(s0[:, None], len(times), axis=1)
        out_f = np.zeros((rows, len(times)))
        out_a = np.zeros((rows, len(times)))
        first = self.phase_of(starts)
        columns = self.phase_of(times)
        age = np.zeros(rows)
        ref = np.zeros(rows)
        key = np.array([""] * rows, dtype=object)
        active = np.zeros(rows, dtype=bool)
        end_survival = np.ones(rows)
        for p, segment in enumerate(self.segments):
            base = segment.base
            carried = active.copy()
            change = carried & (key != base.key)
            if change.any():
                age[change] = base.ages_for(end_survival[change])
            ref[carried] = 0.0
            starting = first == p
            if starting.any():
                local = starts[starting] - segment.start
                ref[starting] = segment.age(local)[0]
                given = np.zeros(rows, dtype=bool)
                if ages is not None and keys is not None:
                    given = starting & (np.asarray(keys, dtype=object) == base.key)
                    age[given] = np.asarray(ages, dtype=float)[given]
                invert = starting & ~given
                if invert.any():
                    age[invert] = base.ages_for(s0[invert])
            active |= starting
            key[active] = base.key
            cols = np.flatnonzero(columns == p)
            if cols.size and active.any():
                exposure, rate = segment.age(times[cols] - segment.start)
                # Rows not yet started give negative ages; they are masked below.
                a = np.maximum(age[:, None] + exposure[None, :] - ref[:, None], 0.0)
                r, f = base.survival(a)
                live = active[:, None] & (times[cols][None, :] >= starts[:, None])
                out_s[:, cols] = np.where(live, r, out_s[:, cols])
                out_f[:, cols] = np.where(live, f * rate[None, :], 0.0)
                out_a[:, cols] = np.where(live, a, 0.0)
            total = segment.age(np.array([segment.end - segment.start]))[0][0]
            age = np.where(active, age + total - ref, age)
            end_survival = np.where(active, base.survival(age)[0], 1.0)
            ref[:] = 0.0
        return out_s, out_f, out_a

    def key_at(self, times):
        return np.array([self.segments[p].base.key for p in self.phase_of(times)], dtype=object)


def grid(bounds, points):
    """Nodes from 0 to the end, uniform within each phase, finer near the start."""
    end = bounds[-1][1]
    parts = [np.geomspace(end * 1e-7, end / points, 12)]
    for start, stop in bounds:
        n = max(8, round(points * (stop - start) / end))
        parts.append(np.linspace(start, stop, n + 1))
    return np.unique(np.r_[0.0, *parts])


class StandbyLeaf:
    """Survival and density of a standby group, as a function of system time."""

    def __init__(self, node, unit, phases, bounds, mode_states, extend=False):
        self.node, self.unit, self.phases = node, unit, phases
        self.mode_states, self.extend = mode_states, extend
        self.members = node["children"]
        self.p = node["switch"]["value"]
        self._build(bounds)

    def _build(self, bounds):
        self.bounds = bounds
        ids = [m["id"] for m in self.members]
        active = [states[ids[0]] for states in self.mode_states]
        self.active = [Track(m, self.unit, self.phases, bounds, active) for m in self.members]
        self.waiting = [None] + [
            Track(
                m, self.unit, self.phases, bounds, [states[m["id"]] for states in self.mode_states]
            )
            for m in self.members[1:]
        ]
        coarse = grid(bounds, GRID)
        fine = grid(bounds, 2 * GRID)
        r_coarse = self._solve(coarse)
        r_fine = self._solve(fine)
        self.error = float(np.max(np.abs(np.interp(coarse, fine, r_fine) - r_coarse)))
        self.grid, self.r = fine, r_fine
        # Piecewise-cubic within each phase: states change only at phase boundaries, where
        # the survival curve may have a kink, so no interpolant spans one.
        self.pieces = []
        for start, stop in bounds:
            inside = (fine >= start) & (fine <= stop)
            self.pieces.append(CubicSpline(fine[inside], r_fine[inside]))
        self.starts = np.array([start for start, _ in bounds])
        self.end = bounds[-1][1]
        # Each phase: the active unit's state, how each spare waits, and the switch.
        self.labels = []
        for a, states in zip(active, self.mode_states, strict=True):
            waits = ", ".join(WAITING[states[m["id"]]] for m in self.members[1:])
            verb = "spare waits" if len(self.members) == 2 else "spares wait"
            self.labels.append(f"{STATE_LABEL[a]} · {verb} {waits} · switch {self.p:.6g}")

    def _solve(self, t):
        mid = (t[:-1] + t[1:]) / 2
        n = len(self.members)
        primary = self.active[0]
        s0, _, _ = primary.run([0.0], [1.0], t)
        total = s0[0].copy()
        failed = [-np.diff(s0[0])]
        waits = []
        # Only the active unit has no waiting track.
        for track in (entry for entry in self.waiting[1:] if entry is not None):
            w, _, ages = track.run([0.0], [1.0], mid)
            waits.append((w[0], ages[0], track.key_at(mid)))
        for j in range(1, n):
            w, ages, keys = waits[j - 1]
            mass = np.zeros_like(mid)
            for i in range(j):
                skipped = np.ones_like(mid)
                for m in range(i + 1, j):
                    skipped = skipped * (1 - waits[m - 1][0])
                mass += failed[i] * self.p * skipped * w
            s, _, _ = self.active[j].run(mid, w, t, ages, keys)
            with np.errstate(invalid="ignore", divide="ignore"):
                conditional = np.where(w[:, None] > 0, s / w[:, None], 0.0)
            started = t[None, :] >= mid[:, None]
            conditional = np.where(started, conditional, 1.0)
            total += (mass[:, None] * np.where(started, conditional, 0.0)).sum(axis=0)
            failed.append((mass[:, None] * -np.diff(conditional, axis=1)).sum(axis=0))
        return np.clip(total, 0.0, 1.0)

    def __call__(self, t):
        t = np.asarray(t, dtype=float)
        if self.extend and t.size and float(np.max(t)) > self.end:
            self._build([(0.0, 2 * float(np.max(t)))])
        t = np.clip(t, 0.0, self.end)
        index = np.maximum(np.searchsorted(self.starts, t, side="right") - 1, 0)
        r, f = np.empty_like(t), np.empty_like(t)
        for i, piece in enumerate(self.pieces):
            mask = index == i
            if mask.any():
                r[mask] = piece(t[mask])
                f[mask] = -piece.derivative()(t[mask])
        return np.clip(r, 0.0, 1.0), np.maximum(f, 0.0)


STATE_LABEL = {"on": "On", "warm": "Warm", "cold": "Cold", "off": "Off"}
WAITING = {"on": "hot", "warm": "warm", "cold": "cold", "off": "off"}


def deploy_phase(node, states):
    """The phase at whose end the item deploys, or None. Deployed items never return to storage."""
    deployed = [state == "deployed" for state in states]
    if any(a and not b for a, b in pairwise(deployed)):
        raise ValueError(node["name"] + ": once deployed, an item cannot be stowed again.")
    if not any(deployed) or deployed[0]:
        return None
    return deployed.index(True) - 1


class DeployLeaf:
    """A deployment item: storage survival, then one demand at the end of its deployment phase."""

    def __init__(self, node, unit, phases, bounds, states):
        self.node = node
        self.p = node["deployment"]["demand"]["value"]
        self.deploys = deploy_phase(node, states)
        self.before = states[0] == "deployed"
        self.at = bounds[self.deploys][1] if self.deploys is not None else math.inf
        self.track = None
        if node.get("source") and not self.before:
            # Stored items age by their Off model, as Un-deployed.
            if not (node.get("state_models") or {}).get("off"):
                raise ValueError(
                    node["name"]
                    + ": set an off model on its Part; it ages by it while Un-deployed."
                )
            self.track = Track(node, unit, phases, bounds, ["off"] * len(phases))
        demand = f"deploys at phase end, {demand_label(node['deployment']['demand'])}"
        storage = self.track.labels[0] if self.track else "No lifetime model"
        self.labels = [
            "Deployed"
            if state == "deployed"
            else f"Stored · {storage}" + (f" · {demand}" if i == self.deploys else "")
            for i, state in enumerate(states)
        ]

    def storage(self, t):
        if self.track is None:
            return np.ones_like(t), np.zeros_like(t)
        s, f, _ = self.track.run([0.0], [1.0], t)
        return s[0], f[0]

    def __call__(self, t):
        t = np.atleast_1d(np.asarray(t, dtype=float))
        if self.before:
            return np.ones_like(t), np.zeros_like(t)
        r, f = self.storage(np.minimum(t, self.at))
        after = t >= self.at
        return np.where(after, self.p * r, r), np.where(after, 0.0, f)

    def age_at(self, i, t):
        if self.track is None:
            return None
        return float(self.track.run([0.0], [1.0], [min(t, self.at)])[2][0][0])


def deployment(node):
    """A part's validated deployment setting."""
    value = node.get("deployment")
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(node["name"] + ": enter the deployment's probability of success.")
    return {"demand": validate_demand(value.get("demand"), node["name"] + " deployment")}
