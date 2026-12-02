"""Independent, nonrepairable system logic and its inspectable calculation trail.

Every leaf is a distinct installed instance. Shared physical events and dependent
failures require a different evaluator; duplicate node identities are rejected.
"""

import math
import warnings
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pandas as pd
from scipy.integrate import IntegrationWarning, quad
from scipy.optimize import brentq

from reliability_core.identity import identifier

SETTINGS = {
    "unit": "hours",
    "confidence": 95,
    "tree": {"id": "root", "kind": "series", "name": "System", "children": []},
}
VIEW = {
    "selected": "Independent system",
    "plot_view": "Survival",
    "mission": 1000.0,
    "horizon": 3000.0,
    "show_ci": True,
}
VIEWS = {
    "Survival": "R",
    "Failure probability (CDF)": "F",
    "Density (PDF)": "f",
    "Hazard / failure rate": "h",
    "Cumulative hazard": "H",
    "FIT": "FIT",
    "Importance over time": "importance",
}
ASSUMPTIONS = [
    "Distinct installed instances fail independently; all redundancy is active.",
    "No repairs, standby switching, load sharing, or common-cause failures.",
    "Predictions use pinned part models at constant operating conditions.",
]


def walk(node):
    yield node
    for child in node.get("children", []):
        yield from walk(child)


def elements(tree):
    """Blocks evaluated as one element: parts outside standby groups, and standby groups."""
    if tree["kind"] in ("part", "standby"):
        return [tree]
    return [e for child in tree.get("children", []) for e in elements(child)]


def find(tree, node_id):
    return next(n for n in walk(tree) if n["id"] == node_id)


MAX_BLOCKS = 500
MAX_DEPTH = 24


def validate(tree, complete=True):
    """Limits apply after subsystem insertion; each editable design keeps 80 blocks and 8 levels."""
    seen = set()

    def visit(n, depth):
        if depth > MAX_DEPTH or len(seen) >= MAX_BLOCKS:
            raise ValueError(
                f"Use at most {MAX_BLOCKS} blocks and {MAX_DEPTH} levels, including subsystem contents."
            )
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or n["id"] in seen:
            raise ValueError("Every installed instance and group needs a unique identity.")
        seen.add(n["id"])
        if n.get("kind") not in {"part", "series", "parallel", "koon", "standby"}:
            raise ValueError("Unsupported system block.")
        if not str(n.get("name", "")).strip():
            raise ValueError("Give every block a name.")
        if n["kind"] == "part":
            if n.get("children"):
                raise ValueError("A part cannot contain other blocks.")
            if n.get("deployment") is not None:
                from system_standby import deployment

                n["deployment"] = deployment(n)
            if complete and not n.get("source") and not n.get("deployment"):
                if n.get("subsystem"):
                    raise ValueError(
                        n["name"]
                        + ": pin a saved design or a system-level model for this subsystem."
                    )
                raise ValueError(n["name"] + ": select a saved part model.")
            return
        children = n.get("children", [])
        if not isinstance(children, list):
            raise ValueError("Group members must be a list.")
        if complete and not children:
            raise ValueError(n["name"] + ": add a part or group.")
        if n["kind"] == "standby" and complete:
            from system_standby import validate_standby

            validate_standby(n)
        k = n.get("k", 1)
        if n["kind"] == "koon" and (
            isinstance(k, bool)
            or not isinstance(k, int)
            or k < 1
            or (complete and k > len(children))
        ):
            raise ValueError(n["name"] + ": K must be between 1 and the number of members.")
        for child in children:
            visit(child, depth + 1)

    visit(tree, 0)
    for node in walk(tree):
        if "operating_states" in node:
            raise ValueError(
                node["name"]
                + ": coupled combinations (operating requirements) are no longer supported. "
                "Open the design and choose a group type or a requirement in each mode instead."
            )


def count_distribution(children):
    """Exact probabilities of each working count and their signed time derivatives."""
    shape = np.asarray(children[0][0]).shape
    p, d = [np.ones(shape)], [np.zeros(shape)]
    for r, f in children:
        q = [np.zeros(shape) for _ in range(len(p) + 1)]
        e = [np.zeros(shape) for _ in q]
        for j in range(len(p)):
            q[j] += p[j] * (1 - r)
            e[j] += d[j] * (1 - r) + p[j] * f
            q[j + 1] += p[j] * r
            e[j + 1] += d[j] * r - p[j] * f
        p, d = q, e
    return p, d


def change_tree(tree, action):
    """Validate each structural edit before replacing the recoverable draft."""
    result = deepcopy(tree)
    node = find(result, action["id"])
    op = action["op"]
    if op == "add":
        if node["kind"] == "part":
            raise ValueError("Select a group to add a member.")
        child = deepcopy(action["node"])
        node["children"].append(child)
    elif op == "remove":
        if node is result:
            raise ValueError("The root system cannot be removed.")
        parent = next(n for n in walk(result) if node in n.get("children", []))
        parent["children"].remove(node)
    elif op == "move":
        parent = next(n for n in walk(result) if node in n.get("children", []))
        items = parent["children"]
        index = items.index(node)
        target = index + int(action["direction"])
        if 0 <= target < len(items):
            items[index], items[target] = items[target], items[index]
    elif op == "update":
        for key in ("name", "kind", "k", "source", "part_id", "part_name", "part_revision"):
            if key in action:
                node[key] = deepcopy(action[key])
    else:
        raise ValueError("Unsupported diagram edit.")
    validate(result, False)
    return result


def part_node(part):
    return {
        "id": identifier(),
        "kind": "part",
        "name": part["name"],
        "part_id": part["id"],
        "part_name": part["name"],
        "part_revision": part.get("revision", ""),
        "source": deepcopy(part.get("model")),
    }


def install_part(tree, parent_id, part_id, parts, *, allow_unmodeled=False):
    """Install an existing project Part, pinning its identity and saved model."""
    part = next((p for p in parts if p["id"] == part_id), None)
    if part is None:
        raise ValueError("Choose an existing Part in this project.")
    if not part.get("model") and not allow_unmodeled:
        raise ValueError("Select a saved system model for this Part first.")
    child = part_node(part)
    used = {n["name"] for n in walk(tree)}
    number = 1
    while f"{part['name']} {number}" in used:
        number += 1
    child["name"] = f"{part['name']} {number}"
    return change_tree(tree, {"op": "add", "id": parent_id, "node": child})


def gate(node, fault=False):
    if node.get("required") is False:
        return "Never fails" if fault else "Not required"
    if node.get("off"):
        return "Always failed (Off)" if fault else "Off"
    if node["kind"] == "part":
        if node.get("deployment"):
            return "Fails in storage or to deploy" if fault else "Deployment item"
        return "Failure" if fault else "Part"
    if node["kind"] == "standby":
        spares = len(node["children"]) - 1
        label = f"1 active + {spares} spare{'s' if spares != 1 else ''}"
        return "Spares exhausted or switch fails" if fault else label
    if node["kind"] == "series":
        return "OR" if fault else "Series"
    if node["kind"] == "parallel":
        return "AND" if fault else "Parallel"
    n = len(node["children"])
    k = node.get("k", 1)
    return f"{n - k + 1} of {n} fail" if fault else f"{k} of {n} work"


def probability(children, k):
    """Poisson-binomial survival and exact time derivative, also for unequal parts."""
    p, d = count_distribution(children)
    return np.clip(sum(p[k:]), 0, 1), np.maximum(-sum(d[k:]), 0)


def distribution(source):
    from mission_workspace import source_from_run
    from snapshots import unpack

    # Reuse the positive-lifetime eligibility rule even for imported documents.
    run = {
        "id": source["run_id"],
        "analysis_id": source["analysis_id"],
        "analysis_name": source["analysis_name"],
        "created_at": source["saved_at"],
        "result": source["payload"],
        "settings": source["settings"],
        "view": source["view"],
    }
    source_from_run(run, source["model"])
    if source["kind"] not in {"life", "alt"}:
        raise ValueError("Use a positive-lifetime Life Data or ALT model.")
    fit = unpack(source["payload"]).fits[source["model"]]
    if source["kind"] == "life":
        return fit.distribution
    from alt import stress_values

    view = source["view"]
    settings = source["settings"]
    # The fit's life-stress relationship determines whether two stresses are needed.
    from alt import DUAL_MODELS

    dual = source["model"] in DUAL_MODELS
    stresses = [
        float(stress_values([view["use_stress" + suffix]], settings["stress_unit" + suffix])[0])
        for suffix in (["", "2"] if dual else [""])
    ]
    return fit.distribution(stresses if dual else stresses[0], 0.95)


def evaluators(tree, unit):
    from analysis import distribution_values
    from mission_workspace import time_factor

    result = {}
    for node in walk(tree):
        if node["kind"] != "part":
            continue
        source = node["source"]
        try:
            factor = time_factor(unit, source["unit"])
        except ValueError:
            raise ValueError(
                node["name"]
                + ": cannot convert "
                + unit
                + " to "
                + source["unit"]
                + ". Choose a compatible system time unit."
            ) from None
        dist = distribution(source)

        def evaluate(t, dist=dist, factor=factor):
            t = np.asarray(t, dtype=float) * factor
            with np.errstate(all="ignore"):
                r = np.asarray(distribution_values(dist, t, "SF"), dtype=float)
                f = np.asarray(distribution_values(dist, t, "PDF"), dtype=float) * factor
            return r, f

        result[node["id"]] = evaluate
    return result


def evaluate(tree, t, leaves, values=None):
    if tree.get("required") is False:
        # Not required in this mode: it cannot fail the system, though its parts still age.
        for child in tree.get("children", []):
            evaluate(child, t, leaves, values)
        shape = np.asarray(t, dtype=float).shape
        r, f = np.ones(shape), np.zeros(shape)
        if values is not None:
            values[tree["id"]] = (r, f)
        return r, f
    if tree.get("off"):
        # Off: the element ages by its off model but cannot meet any requirement.
        shape = np.asarray(t, dtype=float).shape
        r, f = np.zeros(shape), np.zeros(shape)
        if values is not None:
            values[tree["id"]] = (r, f)
        return r, f
    if tree["kind"] in ("part", "standby"):
        r, f = leaves[tree["id"]](t)
    else:
        children = [evaluate(n, t, leaves, values) for n in tree["children"]]
        k = (
            len(children)
            if tree["kind"] == "series"
            else tree.get("k", 1)
            if tree["kind"] == "koon"
            else 1
        )
        r, f = probability(children, k)
    if values is not None:
        values[tree["id"]] = (r, f)
    return r, f


def formula(node, symbols):
    symbol = symbols[node["id"]]
    if node.get("required") is False:
        return rf"R_{{{symbol}}}(t) = 1"
    if node.get("off"):
        return rf"R_{{{symbol}}}(t) = 0"
    if node["kind"] == "part":
        if node.get("deployment"):
            return rf"R_{{{symbol}}}(t) = p_{{\mathrm{{deploy}}}} R_{{\mathrm{{storage}}}}(T_d)\ (t \ge T_d)"
        return rf"R_{{{symbol}}}(t) = R_{{\mathrm{{part}}}}(t)"
    if node["kind"] == "standby":
        return (
            rf"R_{{{symbol}}}(t) = R_A(t) + \int_0^t f_A(\tau)\, p_s\, R_B(t \mid \tau)\, d\tau"
            r"\ (\text{spares in order})"
        )
    c = [rf"R_{{{symbols[n['id']]}}}(t)" for n in node["children"]]
    if node["kind"] == "series":
        rhs = r"\cdot ".join(c)
    elif node["kind"] == "parallel":
        rhs = "1-" + r"\cdot ".join("(" + f"1-{v}" + ")" for v in c)
    else:
        k = node["k"]
        n = len(c)
        rhs = r"\sum_{j=%d}^{%d}[z^j]\prod_{i\in\{%s\}}[(1-R_i(t))+zR_i(t)]" % (  # noqa: UP031 - preserve LaTeX braces
            k,
            n,
            ",".join(str(symbols[c["id"]]) for c in node["children"]),
        )
    return rf"R_{{{symbol}}}(t) = " + rhs


def source_label(node):
    """What a block's value comes from, for the calculation trail."""
    from system_standby import demand_label

    if node["kind"] == "standby":
        return "Switch " + demand_label(node["switch"])
    if node.get("deployment"):
        deploy = "Deployment " + demand_label(node["deployment"]["demand"])
        return f"{node['source']['model']}; {deploy}" if node.get("source") else deploy
    return node["source"]["model"]


def part_equation(source):
    name = source["model"].split(" / ")[0]
    if name.startswith("Weibull competing"):
        return r"R(t)=\exp[-(t/\alpha_1)^{\beta_1}-(t/\alpha_2)^{\beta_2}]"
    if name.startswith("Weibull mixture"):
        return r"R(t)=p\exp[-(t/\alpha_1)^{\beta_1}]+(1-p)\exp[-(t/\alpha_2)^{\beta_2}]"
    family = name.split(" ")[0]
    return {
        "Weibull": r"R(t)=\exp[-(u/\alpha)^\beta]",
        "Exponential": r"R(t)=\exp[-\lambda u]",
        "Lognormal": r"R(t)=1-\Phi((\ln u-\mu)/\sigma)",
        "Gamma": r"R(t)=Q(\beta,u/\alpha)",
        "Loglogistic": r"R(t)=[1+(u/\alpha)^\beta]^{-1}",
    }[family] + r",\quad u=\max(t-\gamma,0)"


def substitution(node, result):
    """A numeric expression using the same pinned inputs as the evaluator."""
    nodes = list(walk(result.tree))
    rows = result.comparison.set_index("Symbol")

    def number(x):
        return f"{float(x):.8g}"

    def symbol(n):
        return "R" + str(nodes.index(n) + 1)

    def value(n):
        return number(rows.loc[symbol(n), "Reliability"])

    if node.get("required") is False:
        return f"Not required in this mode, so it cannot fail the system: {symbol(node)} = 1"
    group = next((n for n in nodes if n["kind"] == "standby" and node in n["children"]), None)
    if group is not None:
        return f"Evaluated with its standby group, {group['name']}."
    if node["kind"] == "standby":
        from system_standby import demand_label

        error = getattr(result, "standby_errors", {}).get(node["id"])
        return (
            "The active unit runs until it fails; the switch then brings in the first spare that "
            f"has not failed while waiting, succeeding with probability {demand_label(node['switch'])}. "
            "Each unit ages while waiting and while active, carrying age by equal survival. "
            "Summed over a time grid aligned with the phases"
            + (f" (quadrature error estimate {error:.1e})" if error is not None else "")
            + f": {symbol(node)} = {value(node)}"
        )
    if node.get("deployment"):
        from system_standby import demand_label

        return (
            "Stored until the end of its last Un-deployed phase, aging by its Off model when it has "
            "a lifetime model, then deploys once with probability "
            f"{demand_label(node['deployment']['demand'])}: {symbol(node)} = {value(node)}"
        )
    if getattr(result, "phased_logic", False) and node["kind"] != "part":
        rule = rows.loc[symbol(node), "Rule"]
        return (
            "Requirements differ between phases, so the block succeeds only if each phase's "
            f"requirement is met at the end of that phase ({rule}). Evaluated exactly over the "
            f"phase in which each element fails (phased decision diagram): {symbol(node)} = {value(node)}"
        )
    standby = getattr(result, "standby_states", {}).get(node["id"])
    if node["kind"] == "part" and standby == "off":
        return (
            "Off for the whole evaluation: it ages by its off state model but cannot meet any "
            f"requirement, so {symbol(node)} = {value(node)}"
        )
    if node["kind"] == "part" and standby and standby != "on":
        return (
            f"{standby.capitalize()} for the whole evaluation, aging by its {standby} state model: "
            f"{symbol(node)} = {value(node)}"
        )
    if node["kind"] == "part" and getattr(result, "phased_mission", None):
        phased = result.phase_elements[result.phase_elements["Element ID"] == node["id"]]
        steps = [
            f"{row['Phase']}: {row['State']}, {row['Model']}, age {number(row['Age at phase end'])} "
            f"{row['Age unit']} at phase end, R = {number(row['Working at phase end'])}"
            for row in phased.to_dict("records")
        ]
        return (
            "Age accumulates per phase (duty, unit conversion and stress acceleration); "
            "state changes carry age by equal survival.\n"
            + "\n".join(steps)
            + f"\n{symbol(node)} = {value(node)}"
        )
    if node["kind"] == "part":
        from mission_workspace import time_factor

        source = node["source"]
        dist = distribution(source)
        t = result.target * time_factor(result.unit, source["unit"])
        u = number(max(t - getattr(dist, "gamma", 0), 0))
        name = source["model"]
        if name.startswith("Weibull mixture") or name.startswith("Weibull competing"):
            a, b, c, d = [
                number(getattr(dist, k)) for k in ["alpha_1", "beta_1", "alpha_2", "beta_2"]
            ]
            first = f"({number(t)}/{a})^{b}"
            second = f"({number(t)}/{c})^{d}"
            expression = (
                f"exp(-{first}-{second})"
                if "competing" in name
                else f"{number(dist.proportion_1)}*exp(-{first}) + {number(1 - dist.proportion_1)}*exp(-{second})"
            )
        elif name.startswith("Weibull"):
            expression = f"exp(-({u}/{number(dist.alpha)})^{number(dist.beta)})"
        elif name.startswith("Exponential"):
            expression = f"exp(-{number(dist.Lambda)}*{u})"
        elif name.startswith("Lognormal"):
            expression = (
                f"1-Phi((ln({u})-({number(dist.mu)}))/{number(dist.sigma)})"
                if float(u) > 0
                else "1 (before the threshold)"
            )
        elif name.startswith("Gamma"):
            expression = f"Q({number(dist.beta)}, {u}/{number(dist.alpha)})"
        else:
            expression = f"1/(1+({u}/{number(dist.alpha)})^{number(dist.beta)})"
        return f"t_part = {number(result.target)} {result.unit} * {number(time_factor(result.unit, source['unit']))} = {number(t)} {source['unit']}\n{symbol(node)} = {expression} = {value(node)}"
    inputs = [value(c) for c in node["children"]]
    if node["kind"] == "series":
        expression = " * ".join(inputs)
    elif node["kind"] == "parallel":
        expression = "1 - " + " * ".join("(1-" + v + ")" for v in inputs)
    else:
        # The coefficients are the probabilities of exactly j functioning members.
        coefficients = np.array([1.0])
        for c in inputs:
            p = float(c)
            coefficients = np.convolve(coefficients, [1 - p, p])
        return (
            "P(exactly j working), j=0..N: ["
            + ", ".join(number(p) for p in coefficients)
            + f"]\n{symbol(node)} = "
            + " + ".join(number(p) for p in coefficients[node["k"] :])
            + f" = {value(node)}"
        )
    return f"{symbol(node)} = {expression} = {value(node)}"


def alt_equations(source):
    """Fitted stress-life law, inputs in their model units, and conditional scale."""
    if source["kind"] != "alt":
        return []
    from alt import DUAL_MODELS, stress_values
    from snapshots import unpack

    fit = unpack(source["payload"]).fits[source["model"]]
    laws = {
        "Exponential": r"L=b\exp(a/S)",
        "Eyring": r"L=\exp(a/S-c)/S",
        "Power": r"L=aS^n",
        "Dual Exponential": r"L=c\exp(a/S_1+b/S_2)",
        "Power Exponential": r"L=cS_2^n\exp(a/S_1)",
        "Dual Power": r"L=cS_1^mS_2^n",
    }
    stresses = [
        float(
            stress_values(
                [source["view"]["use_stress" + suffix]], source["settings"]["stress_unit" + suffix]
            )[0]
        )
        for suffix in (["", "2"] if source["model"] in DUAL_MODELS else [""])
    ]
    life = float(np.exp(fit.loglife(stresses if len(stresses) == 2 else stresses[0])[0]))
    return [
        laws[fit.relationship],
        r",\quad ".join(f"{k}={v:.8g}" for k, v in fit.parameters.items()),
        r",\quad ".join(rf"S_{{{i + 1}}}={v:.8g}" for i, v in enumerate(stresses)),
        rf"L={life:.8g},\quad "
        + {"Weibull": r"\alpha=L", "Lognormal": r"\mu=\ln L", "Exponential": r"\lambda=1/L"}[
            fit.family
        ],
    ]


def calculate(settings, view):
    tree = settings["tree"]
    validate(tree)
    unit = settings["unit"]
    confidence = float(settings.get("confidence", 95)) / 100
    if not math.isfinite(confidence) or not 0 < confidence < 1:
        raise ValueError("Confidence level must be strictly between 0 and 100 percent.")
    from system_mission import NOMINAL, logic_signature, phase_logic

    mission = settings.get("phased_mission")
    design = tree
    standby = False
    states = {}
    if mission is not None:
        from system_mission import calculate_phased, validate_mission
        from system_mission import evaluators as phased

        mission = validate_mission(mission)
        leaves, bounds, logic = phased(tree, unit, mission)
        # A phased mission defines its own length; results stop at the end of the last phase.
        target = horizon = bounds[-1][1]
        boundaries = [end for _, end in bounds]
        if len({logic_signature(entry["tree"]) for entry in logic}) > 1:
            result, system = calculate_phased(
                tree, settings, mission, leaves, bounds, logic, ASSUMPTIONS
            )
            from system_importance import attach_phased

            attach_phased(result, system, mission)
            result = _with_phases(result, mission, leaves, bounds, logic, system.reliability)
            _standby_notes(result, leaves)
            _mission_intervals(
                result,
                design,
                lambda t, changes: system.with_leaves(changes).reliability(t),
                _rebuilder(unit, mission["phases"], bounds, [e["states"] for e in logic]),
            )
            return result
        # The same requirements in every phase: success at the end of the mission is exact.
        tree = logic[0]["tree"]
    else:
        target = float(view["mission"])
        horizon = float(view["horizon"])
        if not math.isfinite(target) or not math.isfinite(horizon) or target <= 0 or horizon <= 0:
            raise ValueError("Operating life and plot range must be positive, finite numbers.")
        # Without phases the design runs in its Nominal mode for the whole evaluation.
        states, tree = phase_logic(design, NOMINAL, "Nominal mode")
        validate(tree)
        standby = any(state != "on" for state in states.values()) or any(
            node["kind"] == "standby" for node in walk(tree)
        )
        if standby:
            from system_mission import element_leaves

            phase = {"name": "Nominal", "profile": None}
            leaves = element_leaves(tree, unit, [phase], [(0.0, horizon)], [states], extend=True)
        else:
            leaves = evaluators(tree, unit)
        boundaries, bounds, logic = [], [], []
    # Avoid the density singularities at zero of some valid lifetime models.
    times = np.unique(
        np.r_[
            np.geomspace(max(horizon * 1e-8, 1e-12), horizon, 100),
            np.linspace(horizon / 300, horizon, 300),
            target,
            boundaries,
        ]
    )
    r, f = evaluate(tree, times, leaves)
    if not np.isfinite(r).all() or not np.isfinite(f).all():
        raise ValueError(
            "The selected models overflow over this range. Reduce the plot range or review their parameters."
        )
    with np.errstate(all="ignore"):
        h = np.divide(f, r, out=np.full_like(r, np.nan), where=r > 0)
        H = -np.log(r)
    curves = pd.DataFrame({"Time": times, "R": r, "F": 1 - r, "f": f, "h": h, "H": H})
    from mission_workspace import time_factor

    if unit != "cycles":
        curves["FIT"] = h / time_factor(unit, "hours") * 1e9
    values = {}
    rt, ft = evaluate(tree, np.array([target]), leaves, values)
    symbols = {n["id"]: i + 1 for i, n in enumerate(walk(tree))}
    rows = []
    for node in walk(tree):
        # Standby members are evaluated with their group, so they have no value of their own.
        nr = values[node["id"]][0] if node["id"] in values else None
        children = node.get("children", [])
        inputs = ", ".join(
            f"R{symbols[c['id']]}={float(values[c['id']][0][0]):.8g}"
            for c in children
            if c["id"] in values
        )
        rows.append(
            {
                "Block": node["name"],
                "Symbol": "R" + str(symbols[node["id"]]),
                "Rule": gate(node),
                "Inputs": inputs or source_label(node),
                "Reliability": None if nr is None else float(nr[0]),
                "Failure probability": None if nr is None else float(1 - nr[0]),
                "Equation": formula(node, symbols),
            }
        )
    quantiles = []
    for q in [0.1, 0.5, 0.9]:
        hi = max(target, horizon)
        # Beyond a phased mission's end, states and profiles are undefined.
        for _ in range(1 if mission else 60):
            if float(evaluate(tree, np.array([hi]), leaves)[0][0]) <= 1 - q:
                break
            hi *= 2
        else:
            continue
        try:
            value = brentq(
                lambda t, q=q: float(evaluate(tree, np.array([t]), leaves)[0][0]) - (1 - q), 0, hi
            )
            quantiles.append({"Failed fraction": q, "Life": value})
        except (ValueError, OverflowError):
            pass
    # Restricted mean is always explicitly tied to a finite operating horizon.
    with warnings.catch_warnings():
        warnings.simplefilter("error", IntegrationWarning)
        try:
            restricted = quad(
                lambda t: float(evaluate(tree, np.array([t]), leaves)[0][0]),
                0,
                horizon,
                epsrel=1e-6,
                limit=150,
            )[0]
        except (IntegrationWarning, ValueError):
            restricted = None
    result = SimpleNamespace(
        workspace="system",
        unit=unit,
        confidence=confidence,
        tree=deepcopy(tree),
        curves=curves,
        comparison=pd.DataFrame(rows),
        quantiles=pd.DataFrame(quantiles),
        target=target,
        reliability=float(rt[0]),
        density=float(ft[0]),
        horizon=horizon,
        restricted_mean=restricted,
        notices=ASSUMPTIONS.copy(),
    )
    from system_importance import attach as attach_importance

    attach_importance(result, tree, leaves, target, horizon)

    def same(t, changes):
        return evaluate(tree, t, {**leaves, **changes})[0]

    if mission:
        result = _with_phases(
            result, mission, leaves, bounds, logic, lambda t: evaluate(tree, t, leaves)[0]
        )
        _standby_notes(result, leaves)
        states_by_phase = [entry["states"] for entry in logic]
        _mission_intervals(
            result, design, same, _rebuilder(unit, mission["phases"], bounds, states_by_phase)
        )
        return result
    if standby:
        from system_mission import NOTES

        result.notices = [ASSUMPTIONS[0], NOTES[1]]
        result.standby_states = {k: v for k, v in states.items() if v != "on"}
        _standby_notes(result, leaves)
        nominal = [{"name": "Nominal", "profile": None}]
        _mission_intervals(
            result, tree, same, _rebuilder(unit, nominal, [(0.0, horizon)], [states], extend=True)
        )
        return result
    from system_uncertainty import attach

    attach(result, leaves)
    return result


def _with_phases(result, mission, leaves, bounds, logic, through):
    from system_mission import NOTES, tables

    result.phased_mission = mission
    result.phases, result.phase_elements = tables(mission, leaves, bounds, logic, through)
    result.notices = [ASSUMPTIONS[0], *NOTES]
    return result


def _rebuilder(unit, phases, bounds, states, extend=False):
    """Element evaluators for a design whose fits have moved, for the named elements only."""
    from system_mission import element_leaves

    return lambda tree, ids: element_leaves(
        tree, unit, phases, bounds, states, extend=extend, only=ids
    )


def _mission_intervals(result, tree, reliability, rebuild):
    from system_uncertainty import attach_numerical

    attach_numerical(result, tree, reliability, rebuild)


def _standby_notes(result, leaves):
    """Each standby group's quadrature error estimate, kept with the result and its notes."""
    from system_standby import StandbyLeaf

    groups = {key: leaf for key, leaf in leaves.items() if isinstance(leaf, StandbyLeaf)}
    if not groups:
        return
    result.standby_errors = {key: leaf.error for key, leaf in groups.items()}
    result.notices = [
        *result.notices,
        "Standby groups: the switch brings in the first spare that has not failed while waiting, "
        "with one fixed success probability per switchover; switches do not degrade and a failed "
        "switchover is not retried.",
        *(
            f"{leaf.node['name']}: quadrature error estimate {leaf.error:.1e}."
            for leaf in groups.values()
        ),
    ]


TABLES = [
    "curves",
    "comparison",
    "quantiles",
    "phases",
    "phase_elements",
    "importance",
    "importance_curves",
    "cut_sets",
]


def pack_result(r):
    from snapshots import table

    return {
        "schema": 1,
        "package_version": "0.9.0",
        "workspace": "system",
        "uncertainty": deepcopy(getattr(r, "uncertainty", {"status": "legacy"})),
        **{
            k: deepcopy(getattr(r, k))
            for k in [
                "unit",
                "confidence",
                "tree",
                "target",
                "reliability",
                "density",
                "horizon",
                "restricted_mean",
                "notices",
            ]
        },
        **(
            {"phased_mission": deepcopy(r.phased_mission)}
            if getattr(r, "phased_mission", None)
            else {}
        ),
        **({"phased_logic": True} if getattr(r, "phased_logic", False) else {}),
        **(
            {"cut_set_summary": deepcopy(r.cut_set_summary)}
            if getattr(r, "cut_set_summary", None)
            else {}
        ),
        **(
            {"standby_states": deepcopy(r.standby_states)}
            if getattr(r, "standby_states", None)
            else {}
        ),
        **(
            {"standby_errors": deepcopy(r.standby_errors)}
            if getattr(r, "standby_errors", None)
            else {}
        ),
        **{k: table(getattr(r, k, pd.DataFrame())) for k in TABLES},
    }


def unpack_result(p):
    from snapshots import restore_table

    return SimpleNamespace(
        **{
            k: v
            for k, v in p.items()
            if k
            not in {
                "schema",
                "package_version",
                "curves",
                "comparison",
                "quantiles",
                *TABLES,
            }
        },
        **{k: restore_table(p[k]) if k in p else pd.DataFrame() for k in TABLES},
    )


def chart(r, view="Survival", show_ci=True):
    import plotly.graph_objects as go

    col = VIEWS[view]
    if col == "importance":
        return importance_chart(r)
    if col not in r.curves:
        raise ValueError("FIT requires a time unit convertible to hours.")
    fig = go.Figure(
        go.Scatter(
            x=r.curves.Time,
            y=r.curves[col],
            mode="lines",
            name=view,
            line={"color": "#087f72", "width": 3},
        )
    )
    if show_ci and col in {"R", "F", "H"} and col + "_lower" in r.curves:
        fig.add_trace(
            go.Scatter(
                x=r.curves.Time,
                y=r.curves[col + "_upper"],
                mode="lines",
                line={"width": 0},
                showlegend=False,
                hoverinfo="skip",
                connectgaps=False,
            )
        )
        fig.add_trace(
            go.Scatter(
                x=r.curves.Time,
                y=r.curves[col + "_lower"],
                mode="lines",
                line={"width": 0},
                fill="tonexty",
                fillcolor="rgba(8,127,114,0.16)",
                name=f"{r.confidence:.0%} pointwise CI",
                hoverinfo="skip",
                connectgaps=False,
            )
        )
    _marks(fig, r)
    fig.update_layout(
        height=420,
        margin=dict(l=20, r=20, t=20, b=20),
        xaxis_title="Operating life (" + r.unit + ")",
        yaxis_title=view,
        legend={"orientation": "h", "y": 1.12, "x": 0},
        template="plotly_white",
    )
    if col in {"R", "F"}:
        fig.update_yaxes(tickformat=".0%", range=[0, 1])
    return fig


def _marks(fig, r):
    """The operating life, and each phase's start and name."""
    fig.add_vline(x=r.target, line_dash="dot", line_color="#c8803d")
    phases = getattr(r, "phases", pd.DataFrame())
    for row in phases.to_dict("records") if not phases.empty else []:
        if row["Start"] > 0:
            fig.add_vline(x=row["Start"], line_dash="dash", line_color="#9aa5ad", line_width=1)
        fig.add_annotation(
            x=row["Start"],
            y=1,
            yref="paper",
            text=row["Phase"],
            showarrow=False,
            xanchor="left",
            yanchor="top",
            font={"size": 11, "color": "#5b6770"},
        )


def importance_chart(r):
    """Birnbaum importance over time for the elements that matter most at the target."""
    import plotly.graph_objects as go

    curves = getattr(r, "importance_curves", pd.DataFrame())
    if curves.empty:
        raise ValueError("Calculate the design again to chart importance over time.")
    palette = ["#087f72", "#c8803d", "#4f6fb3", "#a4506c", "#6b7c3a"]
    fig = go.Figure()
    for i, (name, rows) in enumerate(curves.groupby("Element", sort=False)):
        fig.add_trace(
            go.Scatter(
                x=rows.Time,
                y=rows.Birnbaum,
                mode="lines",
                name=str(name),
                line={"color": palette[i % len(palette)], "width": 2.5},
            )
        )
    _marks(fig, r)
    fig.update_layout(
        height=420,
        margin=dict(l=20, r=20, t=20, b=20),
        xaxis_title="Operating life (" + r.unit + ")",
        yaxis_title="Birnbaum importance",
        legend={"orientation": "h", "y": 1.12, "x": 0},
        template="plotly_white",
    )
    fig.update_yaxes(rangemode="tozero")
    return fig


def subsystem_rows(tree):
    """Pinned subsystem sources, and whether each was the newest when calculated."""
    rows = []
    for node in walk(tree):
        meta = node.get("subsystem")
        if not meta:
            continue
        saved = str(meta.get("created_at") or "")[:10]
        source = (
            f"Design: {meta.get('analysis_name') or 'System reliability'}, saved {saved}"
            if meta["source"] == "design"
            else f"System-level model: {meta.get('model')}, saved {saved}"
        )
        newer = meta.get("newer")
        rows.append(
            {
                "Block": node["name"],
                "System": " ".join(filter(None, [meta.get("system_number"), meta["system_name"]]))
                + (f" / revision {meta['system_revision']}" if meta.get("system_revision") else ""),
                "Pinned source": source + " / saved run " + str(meta.get("run_id")),
                "At calculation": f"Not latest: newer source saved {str(newer['created_at'])[:10]}"
                if newer
                else "Latest saved source",
            }
        )
    return pd.DataFrame(rows)


def report_sections(run):
    from reports import static_chart
    from system_uncertainty import contribution_rows

    r = unpack_result(run["result"])
    uncertainty = getattr(r, "uncertainty", {"status": "legacy"})
    available = uncertainty["status"] == "available"
    phased = bool(getattr(r, "phased_mission", None))
    summary = pd.DataFrame(
        [
            ("Mission length" if phased else "Operating life", f"{r.target:g} {r.unit}"),
            ("Reliability", f"{r.reliability:.6%}"),
            ("Failure probability", f"{1 - r.reliability:.6%}"),
            (
                "Method",
                f"Phased mission, {len(r.phased_mission['phases'])} phases, independent elements"
                if phased
                else "Independent active system",
            ),
            (
                "Uncertainty",
                f"{r.confidence:.0%} approximate pointwise confidence intervals"
                if available
                else "System confidence intervals unavailable",
            ),
        ],
        columns=["Measure", "Value"],
    )
    if available and uncertainty.get("target_lower") is not None:
        summary.loc[len(summary)] = [
            "Reliability interval",
            f"{uncertainty['target_lower']:.6%} to {uncertainty['target_upper']:.6%}",
        ]
    if not available and uncertainty.get("issues"):
        summary.loc[len(summary)] = ["Interval availability", " ".join(uncertainty["issues"])]
    trace = r.comparison[["Block", "Symbol", "Rule", "Reliability", "Failure probability"]]
    calculations = pd.DataFrame(
        [
            {
                "Block": n["name"],
                (
                    "Substitution at mission end" if phased else "Substitution at operating life"
                ): substitution(n, r),
            }
            for n in walk(r.tree)
        ]
    )
    sources = pd.DataFrame(
        [
            {
                "Instance": n["name"],
                "Source": n.get("part_name", "")
                + " / revision "
                + n.get("part_revision", "")
                + " / "
                + n["source"]["model"]
                + " / saved run "
                + n["source"]["run_id"],
            }
            for n in walk(r.tree)
            if n["kind"] == "part"
        ]
    )
    return (
        summary,
        static_chart(chart(r, run["view"]["plot_view"], run["view"].get("show_ci", True))),
        [
            ("Calculation trail", trace),
            ("Substituted inputs", calculations),
            ("Life percentiles", r.quantiles),
            ("Part models", sources),
        ]
        + (
            [
                (
                    "Importance",
                    r.importance[
                        [
                            "Rank",
                            "Element",
                            "Element reliability",
                            "Birnbaum",
                            "Criticality",
                            "Improvement potential",
                        ]
                    ],
                ),
                ("Minimal cut sets", r.cut_sets.drop(columns=["Element IDs"], errors="ignore")),
            ]
            if not getattr(r, "importance", pd.DataFrame()).empty
            else []
        )
        + (
            [
                ("Mission phases", r.phases),
                ("Element states by phase", r.phase_elements.drop(columns=["Element ID"])),
            ]
            if phased
            else []
        )
        + (
            [("Subsystems", subsystem_rows(r.tree))]
            if any(n.get("subsystem") for n in walk(r.tree))
            else []
        )
        + (
            [
                (
                    "Sources of estimation uncertainty at operating life",
                    pd.DataFrame(contribution_rows(uncertainty)),
                )
            ]
            if available
            else []
        ),
        r.notices,
    )
