"""Allocation scores and documented scope, separate from the architecture solver."""

import math
from typing import Any

METHODS = {
    "Equal": "Equal allocation",
    "ARINC": "Proportional allocation (ARINC)",
    "FOO": "Feasibility-of-objectives (FOO)",
}
REFERENCE = "https://handbook.reliability.space/en/latest/methodologies/handbook/reliability_prediction_during_project_life_cycle.html#allocation-of-reliability-requirements"
GRADES = {
    "complexity": ("Complexity", "1: simple; 10: highly complex."),
    "technology": (
        "Technology maturity",
        "1: mature, well-established design; 10: least developed design.",
    ),
    "operating_time": (
        "Operating time",
        "1: least operating time; 10: operates throughout the mission. A rating does not change the required test duration.",
    ),
    "environment": ("Environment", "1: benign; 10: harshest operating environment."),
}
HISTORY_COLUMN = "Historical failure probability (%)"


def comparable_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Inactive method drafts do not change the selected allocation's inputs."""
    fields = {
        "Equal": [],
        "ARINC": ["historical_failure"],
        "FOO": list(GRADES),
        "Weighted": ["weight"],
    }.get(settings.get("method") or "", [])
    rules = {
        identity: {
            "fixed": rule.get("fixed"),
            **(
                {field: rule.get(field, 1 if field == "weight" else None) for field in fields}
                if rule.get("fixed") is None
                else {}
            ),
        }
        for identity, rule in settings.get("rules", {}).items()
    }
    return {**settings, "rules": rules}


def score(method: str, rule: dict[str, Any], part: str) -> float:
    """Per-instance score. Historical zero counts are not a zero-risk estimate."""
    if method == "Equal":
        return 1.0
    if method == "ARINC":
        value = rule.get("historical_failure")
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 < value <= 100
        ):
            raise ValueError(
                part
                + ": enter a positive historical mission failure probability (%) up to 100. Zero observed failures do not establish zero failure probability."
            )
        return float(value)
    if method == "FOO":
        values = []
        for field, (label, _) in GRADES.items():
            value = rule.get(field)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 1 <= value <= 10
                or value != int(value)
            ):
                raise ValueError(
                    part + ": rate " + label.lower() + " with a whole number from 1 to 10."
                )
            values.append(value)
        return float(math.prod(values))
    if method == "Weighted":
        # Retained only to reproduce legacy saved custom-weight calculations.
        value = float(rule.get("weight", 1))
        if not math.isfinite(value) or not 0.001 <= value <= 1000:
            raise ValueError("Weights must be between 0.001 and 1,000.")
        return value
    raise ValueError("Choose Equal, ARINC or FOO allocation.")


def is_series(tree: dict[str, Any]) -> bool:
    if tree["kind"] == "part":
        return True
    return tree["kind"] == "series" and all(is_series(n) for n in tree["children"])


def describe(tree: dict[str, Any], method: str, fixed: bool) -> dict[str, Any]:
    return {
        "name": METHODS.get(method, "Custom weights (legacy)"),
        "scope": "Series allocation" if is_series(tree) else "Architecture-adjusted extension",
        "fixed_targets": fixed,
        "reference": REFERENCE if method in METHODS else None,
        "reference_version": "ECSS digital handbook draft v0.4.5, §1.5.4.2.2"
        if method in METHODS
        else None,
    }


def method_notes(method: str, detail: dict[str, Any]) -> list[str]:
    note = {
        "Equal": "Equal allocation assigns the same score to each free installed instance. For a series system without fixed targets, each part target is R_system^(1/N).",
        "ARINC": "ARINC weights use historical mission failure probabilities per installed instance. The denominator is the sum over free instances, a rare-failure approximation to the historical series-system failure probability; it is not the exact union probability. Use comparable history at the specified operating life and conditions, not instantaneous FIT or cumulative lifetime failure counts without an exposure basis.",
        "FOO": "FOO uses the product of four engineering ratings (1–10). Higher complexity, less mature technology, more operating time or harsher environment permits a lower reliability target. Ratings are judgments, not measured failure probabilities or a feasibility guarantee.",
        "Weighted": "Legacy custom weights use R_i = exp(-weight_i × scale). These are not historical ARINC data or FOO grades.",
    }[method]
    notes = [note]
    if detail["scope"] == "Architecture-adjusted extension":
        notes.append(
            "The handbook formulas apply to series systems. This diagram contains parallel or K-of-N groups: the application extends the selected scoring rule by solving R_i = exp(-score_i × scale) through the complete success tree. The normalized weights are allocation inputs, not subsystem shares of system failure probability."
        )
    if detail["fixed_targets"]:
        notes.append(
            "Fixed targets override the selected method. Free scores are normalized over remaining installed instances and the solver meets the residual system requirement. This is a constrained extension of the unconstrained handbook formula."
        )
    notes.append(
        "Normalized weight is per installed instance; multiply by the number of matching instances for its combined share. Weights of free instances sum to one. Scores and weights do not change operating life, model fits or demonstration confidence."
    )
    if detail["reference"]:
        notes.append("Method reference: " + detail["reference_version"] + ". " + REFERENCE)
    return notes


def input_rows(
    requirements: list[dict[str, Any]], rules: dict[str, Any], method: str
) -> list[dict[str, Any]]:
    rows = []
    for g in requirements:
        if method not in {"ARINC", "FOO"}:
            continue
        rule = rules.get(g["id"], {})
        row: dict[str, Any] = {"Part": g["part"], "Instances": ", ".join(g["instances"])}
        if method == "ARINC":
            row[HISTORY_COLUMN] = rule.get("historical_failure")
        else:
            row.update({label: rule.get(field) for field, (label, _) in GRADES.items()})
            row["Grade product"] = g["weight"] if g["fixed"] is None else None
        rows.append(row)
    return rows
