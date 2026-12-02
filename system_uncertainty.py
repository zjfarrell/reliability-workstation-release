"""First-order propagation of saved fit covariance through a system or a mission.

Physical instances are independent conditional on their fitted parameters. Instances
using the same fit share one parameter vector, including across ALT use conditions.
No refitting, random sampling, or multiplication of component confidence endpoints.

An active system at constant conditions uses closed-form survival derivatives. A
mission, a design with dormant elements or standby groups, or one with deployment items uses
sensitivities of the same calculation that gives the point estimate: each fit's
parameters are moved a small step along each axis of its covariance and the affected
elements are recalculated (central differences).
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.special import expit, gammaincc, gammaln
from scipy.stats import norm

Array = NDArray[np.float64]
Record = dict[str, Any]
METHOD = "First-order delta method with shared fit covariance"
NOTES = [
    "Intervals propagate fitted-parameter uncertainty. They are approximate, pointwise confidence intervals, not prediction intervals for an individual system or simultaneous curve bands.",
    "Instances using the same saved fit share parameter uncertainty, while their physical failures remain conditionally independent. Distinct source datasets are assumed independent; unrecorded overlap cannot be detected.",
    "Intervals exclude model selection, common causes, uncertain operating conditions and measurement error. Fixed shape or spread is treated as known. Small samples, heavy censoring and extrapolation can make the approximation inaccurate.",
    "Density, hazard, FIT and restricted mean remain point estimates. Unresolved numerical tails have no interval.",
]
NUMERICAL = "First-order delta method with shared fit covariance; sensitivities by central differences through the mission calculation"
FIXED_INPUTS = (
    "Warm, cold and off estimates, switch probabilities and deployment probabilities are fixed "
    "inputs with their basis; the intervals exclude their uncertainty. State-specific fits "
    "contribute their own covariance."
)
STEP = 1e-2  # in standard deviations along each covariance axis


@dataclass
class Source:
    key: str
    node_id: str
    name: str
    source: Record
    family: str
    parameters: Array
    covariance: Array
    transform: Array
    factor: float


def _covariance(value: Any, size: int, fixed: set[int]) -> Array:
    cov = np.asarray(value, dtype=float)
    if cov.shape != (size, size) or not np.isfinite(cov).all():
        raise ValueError("Saved parameter covariance is missing or invalid.")
    se = np.sqrt(np.maximum(np.diag(cov), 0))
    active = se > 0
    if not active.any() or any(not active[i] and i not in fixed for i in range(size)):
        raise ValueError("Saved parameter covariance is singular or unavailable.")
    # Normalize before checking: dimensional ALT coefficients can differ by many orders.
    scale = np.where(active, se, 1.0)
    correlation = cov / np.outer(scale, scale)
    if (
        not np.allclose(correlation, correlation.T, rtol=1e-9, atol=1e-12)
        or np.any(np.diag(cov) < 0)
        or np.any(correlation[~active] != 0)
        or np.linalg.eigvalsh(correlation[np.ix_(active, active)]).min() <= 1e-10
    ):
        raise ValueError("Saved parameter covariance is not positive definite.")
    return (cov + cov.T) / 2


def _source(node: Record, unit: str) -> Source:
    from mission_workspace import time_factor
    from snapshots import unpack

    source = node["source"]
    saved = source["payload"]["fits"][source["model"]]
    model = source["model"]
    fixed: set[int] = set()
    if source["kind"] == "life":
        if model not in {"Weibull", "Lognormal", "Exponential", "Gamma", "Loglogistic"}:
            raise ValueError("Shifted and compound models do not yet have system intervals.")
        if saved.get("method", "") not in {"MLE", "Maximum Likelihood Estimation (MLE)"}:
            raise ValueError("System intervals require maximum-likelihood source fits.")
        family = model
        names = (
            ["Lambda"]
            if family == "Exponential"
            else ["mu", "sigma"]
            if family == "Lognormal"
            else ["alpha", "beta"]
        )
        p = saved["parameters"]
        params = np.array([p[n] for n in names], dtype=float)
        se = np.array([p[n + "_SE"] for n in names], dtype=float)
        if not np.isfinite(se).all() or np.any(se < 0):
            raise ValueError("Saved parameter standard errors are invalid.")
        cov = np.diag(se**2)
        if len(names) == 2:
            cov[0, 1] = cov[1, 0] = p["Cov_" + "_".join(names)]
            option = "force_beta" if family == "Weibull" else "lognormal_sigma"
            assumed = source["settings"].get(option) if family in {"Weibull", "Lognormal"} else None
            if assumed is not None and float(assumed) == params[1]:
                fixed.add(1)
        transform = np.eye(len(names))
    elif source["kind"] == "alt":
        from alt import DUAL_MODELS, stress_values

        fitted = unpack(source["payload"]).fits[model]
        family = fitted.family
        stresses = [
            float(
                stress_values(
                    [source["view"]["use_stress" + suffix]],
                    source["settings"]["stress_unit" + suffix],
                )[0]
            )
            for suffix in (["", "2"] if model in DUAL_MODELS else [""])
        ]
        loglife, g = fitted.loglife(stresses if len(stresses) == 2 else stresses[0])
        life = float(np.exp(loglife))
        count = len(fitted.parameters)
        transform = np.zeros((1 if family == "Exponential" else 2, count))
        transform[0] = g * (
            -1 / life if family == "Exponential" else 1 if family == "Lognormal" else life
        )
        if family == "Exponential":
            params = np.array([1 / life])
        elif family in {"Weibull", "Lognormal"}:
            shape = "beta" if family == "Weibull" else "sigma"
            transform[1, list(fitted.parameters).index(shape)] = 1
            params = np.array([life if family == "Weibull" else loglife, fitted.parameters[shape]])
        else:
            raise ValueError("This ALT family does not support system intervals.")
        cov = fitted.covariance
    else:
        raise ValueError("Use saved Life Data or ALT fits for system intervals.")
    if not np.isfinite(params).all() or not np.isfinite(transform).all():
        raise ValueError("Parameter uncertainty exceeds the numerical range.")
    positive = params[1:] if family == "Lognormal" else params
    if np.any(positive <= 0):
        raise ValueError("Source distribution parameters are invalid.")
    cov = _covariance(cov, transform.shape[1], fixed)
    # Ignore view, run IDs and annotations: re-saving one fit adds no independent evidence.
    identity = {
        "data": source.get("data_hash") or source["analysis_id"],
        "unit": source["unit"],
        "kind": source["kind"],
        "model": model,
        "fit": {k: saved.get(k) for k in ("parameters", "covariance", "parameter_order", "method")},
        "stress": {k: v for k, v in source["settings"].items() if k.startswith("stress_")},
    }
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return Source(
        key,
        node["id"],
        node["name"],
        source,
        family,
        params,
        cov,
        transform,
        time_factor(unit, source["unit"]),
    )


def survival_gradient(family: str, params: Array, times: Array) -> tuple[Array, Array]:
    """SF and parameter derivatives in natural coordinates (Gamma shape numerically)."""
    t = np.maximum(times, np.finfo(float).tiny)
    a = params[0]
    with np.errstate(all="ignore"):
        if family == "Exponential":
            r = np.exp(-a * t)
            g = (-t * r)[:, None]
        elif family == "Lognormal":
            b = params[1]
            z = (np.log(t) - a) / b
            r = norm.sf(z)
            density = norm.pdf(z) / b
            g = np.column_stack([density, density * z])
        else:
            b = params[1]
            logx = np.log(t) - np.log(a)
            if family == "Weibull":
                power = b * logx
                h = np.exp(power)
                r = np.exp(-h)
                rh = np.exp(power - h)
                g = np.column_stack([rh * b / a, -rh * logx])
            elif family == "Loglogistic":
                r = expit(-b * logx)
                mass = r * expit(b * logx)
                g = np.column_stack([mass * b / a, -mass * logx])
            elif family == "Gamma":
                x = t / a
                r = gammaincc(b, x)
                # Resolve the transition on its sqrt(shape) scale even for large shape.
                step = min(b, np.sqrt(b)) * 1e-4
                derivative = (
                    gammaincc(b - 2 * step, x)
                    - 8 * gammaincc(b - step, x)
                    + 8 * gammaincc(b + step, x)
                    - gammaincc(b + 2 * step, x)
                ) / (12 * step)
                g = np.column_stack([np.exp(b * logx - x - gammaln(b)) / a, derivative])
            else:
                raise ValueError("Unsupported uncertainty family.")
    r = np.where(times <= 0, 1.0, r)
    g[times <= 0] = 0
    # Underflowed upper-tail gradients are zero; never repair other invalid values.
    g[(r == 0) & (t > 0)] = 0
    if not np.isfinite(r).all() or not np.isfinite(g).all():
        raise ValueError("Survival derivatives exceed the numerical range.")
    return r, g


def _weights(values: list[Array], k: int) -> list[Array]:
    """d P(at least k work) / d R_i = P(exactly k-1 of the others work)."""
    result = []
    for i in range(len(values)):
        others = values[:i] + values[i + 1 :]
        if k in {1, len(values)}:
            result.append(
                np.prod([1 - p if k == 1 else p for p in others], axis=0)
                if others
                else np.ones_like(values[i])
            )
            continue
        coefficients = [np.ones_like(values[i])] + [np.zeros_like(values[i]) for _ in range(k - 1)]
        for p in others:
            for j in range(k - 1, -1, -1):
                coefficients[j] = coefficients[j] * (1 - p) + (coefficients[j - 1] * p if j else 0)
        result.append(coefficients[k - 1])
    return result


def _evaluate(
    tree: Record, times: Array, sources: dict[str, Source]
) -> tuple[Array, dict[str, Array]]:
    from system_reliability import probability

    if tree["kind"] == "part":
        src = sources[tree["id"]]
        r, g = survival_gradient(src.family, src.parameters, times * src.factor)
        return r, {src.key: g @ src.transform}
    children = [_evaluate(child, times, sources) for child in tree["children"]]
    values = [r for r, _ in children]
    k = (
        len(children)
        if tree["kind"] == "series"
        else tree.get("k", 1)
        if tree["kind"] == "koon"
        else 1
    )
    r, _ = probability([(p, np.zeros_like(p)) for p in values], k)
    gradients: dict[str, Array] = {}
    for weight, (_, child_gradients) in zip(_weights(values, k), children, strict=True):
        for key, gradient in child_gradients.items():
            contribution = weight[:, None] * gradient
            gradients[key] = gradients.get(key, np.zeros_like(contribution)) + contribution
    return r, gradients


def bounds(reliability: Array, variance: Array, confidence: float) -> tuple[Array, Array]:
    """Complementary-log-log intervals, undefined at rounded probability endpoints."""
    low = np.full_like(reliability, np.nan)
    high = low.copy()
    valid = (reliability > 0) & (reliability < 1) & np.isfinite(variance) & (variance > 0)
    r, v = reliability[valid], variance[valid]
    with np.errstate(all="ignore"):
        h = -np.log(r)
        width = norm.ppf((1 + confidence) / 2) * np.sqrt(v) / (r * h)
        low[valid] = np.exp(-np.exp(np.log(h) + width))
        high[valid] = np.exp(-np.exp(np.log(h) - width))
    return low, high


def _shared_data(representatives: list[Source]) -> list[str]:
    issues = []
    for i, left in enumerate(representatives):
        for right in representatives[i + 1 :]:
            if any(
                left.source.get(field) and left.source[field] == right.source.get(field)
                for field in ("data_hash", "dataset_id", "analysis_id")
            ):
                issues.append(
                    f"{left.name} / {right.name}: different fits reuse a dataset or analysis; their joint covariance is unavailable."
                )
    return issues


def propagate(
    tree: Record, unit: str, times: Array, confidence: float
) -> tuple[Record, Array | None]:
    """All sources must be supported; partial covariance must never look complete."""
    from system_reliability import walk

    sources: dict[str, Source] = {}
    issues = []
    for node in walk(tree):
        if node["kind"] == "part":
            try:
                sources[node["id"]] = _source(node, unit)
            except (ValueError, KeyError, TypeError, OverflowError, np.linalg.LinAlgError) as exc:
                reason = (
                    str(exc)
                    if not isinstance(exc, KeyError)
                    else "Saved covariance fields are missing."
                )
                issues.append(node["name"] + ": " + reason)
    groups: dict[str, list[Source]] = {}
    for src in sources.values():
        groups.setdefault(src.key, []).append(src)
    representatives = [members[0] for members in groups.values()]
    issues.extend(_shared_data(representatives))
    metadata: Record = {
        "status": "unavailable" if issues else "available",
        "method": METHOD,
        "confidence": confidence,
        "issues": issues,
        "groups": [
            {
                "fit": key,
                "model": members[0].source["model"],
                "instances": [s.name for s in members],
                "node_ids": [s.node_id for s in members],
                "run_ids": sorted({s.source["run_id"] for s in members}),
            }
            for key, members in groups.items()
        ],
    }
    if issues:
        return metadata, None
    try:
        r, gradients = _evaluate(tree, times, sources)
        parts = np.array(
            [
                np.einsum("ij,jk,ik->i", gradients[s.key], s.covariance, gradients[s.key])
                for s in representatives
            ]
        )
        if not np.isfinite(parts).all() or np.any(parts < -1e-12):
            raise ValueError("Propagated covariance exceeds the numerical range.")
        parts = np.maximum(parts, 0)
        total = parts.sum(axis=0)
        metadata["contributions"] = [p.tolist() for p in parts]
        return metadata, np.column_stack([r, total])
    except (ValueError, OverflowError, ArithmeticError) as exc:
        metadata.update(status="unavailable", issues=[str(exc)])
        return metadata, None


def attach(result: Any, leaves: Any) -> None:
    """Attach only JSON-safe metadata and tables to the immutable calculation result."""
    from system_reliability import evaluate

    curve_times = result.curves.Time.to_numpy(dtype=float)
    quantile_times = np.array([q["Life"] for q in result.quantiles.to_dict("records")])
    times = np.r_[curve_times, result.target, quantile_times]
    meta, propagated = propagate(result.tree, result.unit, times, result.confidence)
    result.uncertainty = meta
    result.notices.extend(NOTES)
    if propagated is None:
        result.notices.extend(
            "System confidence intervals unavailable: " + issue for issue in meta["issues"]
        )
        return
    r, variance = propagated.T
    # The propagation evaluator must agree with the existing point calculation.
    point_r = evaluate(result.tree, times, leaves)[0]
    if not np.allclose(r, point_r, rtol=1e-8, atol=1e-12):
        meta.update(
            status="unavailable", issues=["Source survival does not match the saved point model."]
        )
        meta.pop("contributions", None)
        result.notices.append("System confidence intervals unavailable: source survival mismatch.")
        return
    density = (
        evaluate(result.tree, quantile_times, leaves)[1] if quantile_times.size else np.array([])
    )
    _apply(result, meta, r, variance, density)


def _apply(result: Any, meta: Record, r: Array, variance: Array, density: Array) -> None:
    """Interval columns, target bounds, variance shares and life bounds from (R, variance)."""
    n = len(result.curves)
    quantile_times = np.array([q["Life"] for q in result.quantiles.to_dict("records")])
    low, high = bounds(r, variance, result.confidence)
    result.curves["R_lower"] = low[:n]
    result.curves["R_upper"] = high[:n]
    result.curves["F_lower"] = 1 - high[:n]
    result.curves["F_upper"] = 1 - low[:n]
    # H is a monotone transformation of R; density/hazard are not.
    with np.errstate(divide="ignore"):
        result.curves["H_lower"] = -np.log(high[:n])
        result.curves["H_upper"] = -np.log(low[:n])

    def finite(value: float) -> float | None:
        return float(value) if np.isfinite(value) else None

    meta["target_lower"] = finite(low[n])
    meta["target_upper"] = finite(high[n])
    meta["target_standard_error"] = finite(np.sqrt(variance[n]))
    contributions = meta.pop("contributions")
    for group, contribution in zip(meta["groups"], contributions, strict=True):
        group["variance_at_target"] = float(contribution[n])
        group["share_at_target"] = float(contribution[n] / variance[n]) if variance[n] > 0 else None
    if quantile_times.size:
        with np.errstate(all="ignore"):
            spread = (
                norm.ppf((1 + result.confidence) / 2)
                * np.sqrt(variance[n + 1 :])
                / (quantile_times * density)
            )
            lower = quantile_times * np.exp(-spread)
            upper = quantile_times * np.exp(spread)
        valid = (
            (density > 0)
            & (quantile_times > 0)
            & np.isfinite(lower)
            & np.isfinite(upper)
            & (lower > 0)
        )
        result.quantiles["Lower life"] = np.where(valid, lower, np.nan)
        result.quantiles["Upper life"] = np.where(valid, upper, np.nan)
    if not np.isfinite(low).all() or not np.isfinite(high).all():
        result.notices.append(
            "Some confidence bounds are unavailable at numerically rounded survival endpoints."
        )


@dataclass
class Fit:
    """One saved fit and every element instance and state that uses it."""

    source: Source
    names: list[str]
    directions: Array
    uses: list[tuple[str, str]]
    elements: set[str]
    instances: list[str]


def _raw_names(src: Source) -> list[str]:
    """The saved fit's own parameters, in the order of its covariance."""
    if src.source["kind"] == "alt":
        from snapshots import unpack

        return list(unpack(src.source["payload"]).fits[src.source["model"]].parameters)
    return (
        ["Lambda"]
        if src.family == "Exponential"
        else ["mu", "sigma"]
        if src.family == "Lognormal"
        else ["alpha", "beta"]
    )


def _raw_values(src: Source, names: list[str]) -> Array:
    saved = src.source["payload"]["fits"][src.source["model"]]["parameters"]
    return np.array([saved[name] for name in names], dtype=float)


def fits(tree: Record, unit: str) -> tuple[dict[str, Fit], list[str]]:
    """Every saved fit in a design: operating fits and state-specific fits, by shared identity.

    Each use is (node ID, "operating" or a state). A standby member's element is its group.
    """
    from system_mission import STATES
    from system_reliability import walk

    owner = {
        child["id"]: node["id"]
        for node in walk(tree)
        if node["kind"] == "standby"
        for child in node["children"]
    }
    found: dict[str, Fit] = {}
    issues: list[str] = []
    for node in walk(tree):
        if node["kind"] != "part":
            continue
        uses = [("operating", node["source"])] if node.get("source") else []
        uses += [
            (state, model["source"])
            for state, model in (node.get("state_models") or {}).items()
            if isinstance(model, dict) and "source" in model
        ]
        for use, source in uses:
            name = node["name"] + ("" if use == "operating" else f" ({STATES[use].lower()} fit)")
            try:
                src = _source({"id": node["id"], "name": name, "source": source}, unit)
                fit = found.get(src.key)
                if fit is None:
                    names = _raw_names(src)
                    if len(names) != len(src.covariance):
                        raise ValueError("Saved parameter covariance is missing or invalid.")
                    active = np.flatnonzero(np.diag(src.covariance) > 0)
                    root = np.linalg.cholesky(src.covariance[np.ix_(active, active)])
                    directions = np.zeros((len(active), len(names)))
                    directions[:, active] = root.T
                    fit = found[src.key] = Fit(src, names, directions, [], set(), [])
            except (ValueError, KeyError, TypeError, OverflowError, np.linalg.LinAlgError) as exc:
                reason = (
                    str(exc)
                    if not isinstance(exc, KeyError)
                    else "Saved covariance fields are missing."
                )
                issues.append(name + ": " + reason)
                continue
            fit.uses.append((node["id"], use))
            fit.elements.add(owner.get(node["id"], node["id"]))
            fit.instances.append(name)
    issues.extend(_shared_data([fit.source for fit in found.values()]))
    return found, issues


def _moved(source: Record, names: list[str], values: Array) -> Record:
    """The saved source with its fit's parameters replaced; nothing else is copied."""
    model = source["model"]
    saved = source["payload"]["fits"][model]
    parameters = {
        **saved["parameters"],
        **{n: float(v) for n, v in zip(names, values, strict=True)},
    }
    fits_ = {**source["payload"]["fits"], model: {**saved, "parameters": parameters}}
    return {**source, "payload": {**source["payload"], "fits": fits_}}


def _swap(node: Record, swaps: dict[tuple[str, str], Record]) -> Record:
    out = dict(node)
    if (node["id"], "operating") in swaps:
        out["source"] = swaps[(node["id"], "operating")]
    if node.get("state_models"):
        out["state_models"] = {
            state: {**model, "source": swaps[(node["id"], state)]}
            if (node["id"], state) in swaps
            else model
            for state, model in node["state_models"].items()
        }
    if "children" in node:
        out["children"] = [_swap(child, swaps) for child in node["children"]]
    return out


def propagate_numerically(
    tree: Record, unit: str, confidence: float, reliability: Any, rebuild: Any
) -> tuple[Record, Array | None]:
    """Shared-fit delta method with sensitivities of the full calculation.

    `reliability(changes)` gives R at the result's times with some element evaluators
    replaced; `rebuild(tree, element_ids)` gives those elements' evaluators for a design
    whose sources have moved. Each fit moves `STEP` standard deviations either way along
    each axis of its covariance (its Cholesky factor), so the variance is the sum of
    squared directional sensitivities.
    """
    found, issues = fits(tree, unit)
    metadata: Record = {
        "status": "unavailable" if issues else "available",
        "method": NUMERICAL,
        "confidence": confidence,
        "issues": issues,
        "groups": [
            {
                "fit": key,
                "model": fit.source.source["model"],
                "instances": fit.instances,
                "node_ids": sorted({node_id for node_id, _ in fit.uses}),
                "run_ids": [fit.source.source["run_id"]],
            }
            for key, fit in found.items()
        ],
    }
    if not issues and not found:
        issues.append("No element has a saved fit with parameter uncertainty.")
        metadata["status"] = "unavailable"
    if issues:
        return metadata, None
    try:
        r = np.asarray(reliability({}), dtype=float)
        parts = []
        for fit in found.values():
            values = _raw_values(fit.source, fit.names)
            total = np.zeros_like(r)
            for direction in fit.directions:
                sides = []
                for sign in (1, -1):
                    moved = values + sign * STEP * direction
                    swaps = {
                        use: _moved(source, fit.names, moved)
                        for use, source in _sources(tree, fit.uses).items()
                    }
                    changes = rebuild(_swap(tree, swaps), fit.elements)
                    sides.append(np.asarray(reliability(changes), dtype=float))
                total += ((sides[0] - sides[1]) / (2 * STEP)) ** 2
            parts.append(total)
        stacked = np.array(parts)
        if not np.isfinite(stacked).all() or not np.isfinite(r).all():
            raise ValueError("Propagated covariance exceeds the numerical range.")
        metadata["contributions"] = [p.tolist() for p in stacked]
        return metadata, np.column_stack([r, stacked.sum(axis=0)])
    except (ValueError, OverflowError, ArithmeticError, KeyError) as exc:
        metadata.update(status="unavailable", issues=[str(exc)])
        return metadata, None


def _sources(tree: Record, uses: list[tuple[str, str]]) -> dict[tuple[str, str], Record]:
    from system_reliability import walk

    nodes = {node["id"]: node for node in walk(tree)}
    return {
        (node_id, use): nodes[node_id]["source"]
        if use == "operating"
        else nodes[node_id]["state_models"][use]["source"]
        for node_id, use in uses
    }


def attach_numerical(result: Any, tree: Record, reliability: Any, rebuild: Any) -> None:
    """Intervals for a mission or a design with standby states, groups or deployment items.

    `reliability(times, changes)` evaluates the same calculation as the point estimate.
    """
    curve_times = result.curves.Time.to_numpy(dtype=float)
    quantile_times = np.array([q["Life"] for q in result.quantiles.to_dict("records")])
    times = np.r_[curve_times, result.target, quantile_times]
    meta, propagated = propagate_numerically(
        tree,
        result.unit,
        result.confidence,
        lambda changes: reliability(times, changes),
        rebuild,
    )
    result.uncertainty = meta
    result.notices = [
        *(n for n in result.notices if not n.startswith("System confidence intervals")),
        *NOTES,
        FIXED_INPUTS,
    ]
    if propagated is None:
        result.notices.extend(
            "System confidence intervals unavailable: " + issue for issue in meta["issues"]
        )
        return
    r, variance = propagated.T
    # Standby groups interpolate a quadrature that may have been extended since the curve
    # was drawn, so agreement is checked to within their error estimates.
    tolerance = 10 * max(getattr(result, "standby_errors", {}).values(), default=0.0) + 1e-12
    if not np.allclose(
        r[: len(curve_times)], result.curves.R.to_numpy(), rtol=1e-8, atol=tolerance
    ):
        meta.update(status="unavailable", issues=["Sensitivities do not reproduce the result."])
        meta.pop("contributions", None)
        result.notices.append("System confidence intervals unavailable: calculation mismatch.")
        return
    # Where the failure probability is within numerical noise of zero, a relative bound
    # would amplify that noise, so no interval is given there.
    floor = max(1e-9, 100 * tolerance)
    variance = np.where(1 - r < floor, np.nan, variance)
    density = np.interp(quantile_times, curve_times, result.curves.f.to_numpy())
    _apply(result, meta, r, variance, density)


def contribution_rows(uncertainty: Record) -> list[Record]:
    """Shares of estimation variance, not shares of physical system failures."""
    if uncertainty.get("status") != "available":
        return []
    return [
        {
            "Instances sharing fit": ", ".join(group["instances"]),
            "Model": group["model"],
            "Variance share (%)": None
            if group["share_at_target"] is None
            else 100 * group["share_at_target"],
        }
        for group in sorted(
            uncertainty["groups"], key=lambda g: g["variance_at_target"], reverse=True
        )
    ]


def reliability_difference(
    baseline: Record, candidate: Record, unit: str, time: float, confidence: float
) -> Record:
    """Candidate minus baseline, preserving covariance of fits shared across designs."""
    from copy import deepcopy

    from system_reliability import walk

    trees = [deepcopy(baseline), deepcopy(candidate)]
    for index, tree in enumerate(trees):
        for node in walk(tree):
            node["id"] = f"{index}:{node['id']}"
    forest = {"kind": "series", "children": trees}
    times = np.array([time])
    meta, propagated = propagate(forest, unit, times, confidence)
    if propagated is None:
        return {"status": "unavailable", "issues": meta["issues"]}
    sources = {
        n["id"]: _source(n, unit) for tree in trees for n in walk(tree) if n["kind"] == "part"
    }
    values = [_evaluate(tree, times, sources) for tree in trees]
    if any(not 0 < float(r[0]) < 1 for r, _ in values):
        return {"status": "unavailable", "issues": ["Unresolved numerical survival endpoint."]}
    representatives = {s.key: s for s in sources.values()}
    variance = 0.0
    any_gradient = False
    for key, src in representatives.items():
        left = values[0][1].get(key, np.zeros((1, len(src.covariance))))
        right = values[1][1].get(key, np.zeros_like(left))
        gradient = right[0] - left[0]
        any_gradient |= bool(np.any(gradient != 0))
        variance += float(gradient @ src.covariance @ gradient)
    if not np.isfinite(variance) or variance < 0 or (variance == 0 and any_gradient):
        return {"status": "unavailable", "issues": ["Unresolved numerical difference variance."]}
    difference = float(values[1][0][0] - values[0][0][0])
    se = float(np.sqrt(variance))
    width = float(norm.ppf((1 + confidence) / 2)) * se
    return {
        "status": "available",
        "method": "First-order normal interval with shared fit covariance",
        "difference": difference,
        "standard_error": se,
        "lower": max(-1.0, difference - width),
        "upper": min(1.0, difference + width),
        "issues": [],
    }
