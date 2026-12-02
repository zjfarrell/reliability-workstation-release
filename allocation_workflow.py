"""Pinned allocation requirements carried into part-owned analyses and test plans."""

import math
from copy import deepcopy
from typing import Any

import numpy as np

Record = dict[str, Any]


def requirement(run: Record, group_id: str) -> Record:
    if run["result"].get("workspace") != "system_allocation":
        raise ValueError("Choose a saved system allocation.")
    r = run["result"]
    group = next((g for g in r["groups"] if g["id"] == group_id), None)
    if group is None:
        raise ValueError("Choose a part requirement from this allocation.")
    conditions = r["settings"]["conditions"]
    if group["conditions"]:
        conditions += "; " + group["condition_label"]
    return {
        "allocation_run_id": run["id"],
        "system_analysis_id": run["analysis_id"],
        "system_name": (run.get("owner") or {}).get("name", run["analysis_name"]),
        "group_id": group_id,
        "kind": group.get("kind", "part"),
        **({"system_id": group["system_id"]} if group.get("system_id") else {}),
        "part_id": group["part_id"],
        "part": group["part"],
        "revision": group["revision"],
        "instances": deepcopy(group["instances"]),
        "reliability": group["reliability"],
        "confidence": group["confidence"],
        "overall_confidence": r["confidence"],
        "requirement_count": len(r["groups"]),
        "mission": r["mission"],
        "unit": r["unit"],
        "conditions": conditions,
        "use_conditions": deepcopy(group["conditions"]),
        "criterion": r["settings"]["criterion"],
        **({"allocation_method": deepcopy(r["method_detail"])} if "method_detail" in r else {}),
    }


def create_work(doc: Record, run: Record, group_ids: list[str], kind: str) -> Record:
    from organization import create_owned_analysis

    if kind not in {"planning", "life"}:
        raise ValueError("Choose a demonstration test plan or Life Data analysis.")
    if not group_ids or len(group_ids) != len(set(group_ids)):
        raise ValueError("Choose one or more different part targets.")
    out = deepcopy(doc)
    for group_id in group_ids:
        req = requirement(run, group_id)
        if req["kind"] != "part":
            raise ValueError(
                req["part"]
                + ": a subsystem's target is allocated within its own System, and a standby "
                "group's is met by its design."
            )
        part = next((p for p in out.get("parts", []) if p["id"] == req["part_id"]), None)
        if part is None:
            raise ValueError(
                "This installed instance has no project Part. Assign it to a Part before creating linked work."
            )
        if part.get("revision", "") != req["revision"]:
            raise ValueError(
                "The Part revision changed. Review the system instances and allocate again before creating new work."
            )
        suffix = "demonstration plan" if kind == "planning" else "allocation analysis"
        base = req["part"] + " · " + suffix
        names = {a["name"] for a in out["analyses"]}
        name, number = base, 2
        while name in names:
            name, number = base + f" ({number})", number + 1
        a: Record = create_owned_analysis(out, "part:" + part["id"], name, kind)
        a["allocation_requirement"] = req
        a["settings"]["unit"] = req["unit"]
        if kind == "planning":
            from planning import required_units

            # Reject impractical/numerically unsupported plans before creating any drafts.
            required_units(req["reliability"], req["confidence"], 0)
            a["settings"].update(
                mode="Plan a test",
                reliability=req["reliability"] * 100,
                confidence=req["confidence"] * 100,
                mission=req["mission"],
                conditions=req["conditions"],
                criterion=req["criterion"],
                allowed_failures=0,
            )
        else:
            a["view"]["mission"] = req["mission"]
        a["notes"] = (
            "Allocated requirement from "
            + req["system_name"]
            + ". Part revision "
            + (req["revision"] or "unspecified")
            + "."
        )
        out["active_analysis"] = a["id"]
    return out


def attach_analysis(doc: Record, run: Record, group_id: str, analysis_id: str) -> Record:
    """Attach explicitly to compatible existing data without changing or refitting it."""
    from mission_workspace import time_factor

    out = deepcopy(doc)
    req = requirement(run, group_id)
    a = next((a for a in out["analyses"] if a["id"] == analysis_id), None)
    if a is None or a["workspace"] != "life" or a.get("part_id") != req["part_id"]:
        raise ValueError("Choose a Life Data analysis owned by this Part.")
    current = a.get("allocation_requirement")
    if current and current != req:
        raise ValueError(
            "This analysis already tracks another allocation. Create a new analysis to retain that requirement."
        )
    part = next((p for p in out.get("parts", []) if p["id"] == req["part_id"]), {})
    if part.get("revision", "") != req["revision"]:
        raise ValueError("The Part revision changed. Review the allocation first.")
    a["view"]["mission"] = req["mission"] * time_factor(req["unit"], a["settings"]["unit"])
    a["allocation_requirement"] = req
    out["active_analysis"] = a["id"]
    return out


def requirement_changed(last: Record | None, analysis: Record | None) -> bool:
    return (last or {}).get("allocation_requirement") != (analysis or {}).get(
        "allocation_requirement"
    )


def assessment(run: Record) -> Record:
    """Assess a recorded result against its pinned requirement; never fit data here."""
    req = run.get("allocation_requirement")
    if not req:
        return {"status": "No allocated requirement"}
    settings, payload = run["settings"], run["result"]
    kind = payload.get("workspace", "life")
    result: Record = {
        "status": "Not evaluated",
        "target": req["reliability"],
        "confidence": req["confidence"],
        "point": None,
        "lower": None,
    }
    from mission_workspace import time_factor

    try:
        mission = req["mission"] * time_factor(req["unit"], settings["unit"])
        if kind == "planning":
            matching = (
                settings.get("mode") in {"Plan a test", "Evaluate a test"}
                and math.isclose(settings.get("mission", -1), mission, rel_tol=1e-12)
                and settings.get("conditions") == req["conditions"]
                and settings.get("criterion") == req["criterion"]
                and math.isclose(
                    settings.get("reliability", -1), req["reliability"] * 100, rel_tol=1e-12
                )
                and math.isclose(
                    settings.get("confidence", -1), req["confidence"] * 100, rel_tol=1e-12
                )
            )
            if not matching:
                return {**result, "status": "Plan inputs differ from allocated requirement"}
            if payload["mode"] == "Plan a test":
                return {**result, "status": "Plan only · no test outcomes"}
            from planning import lower_reliability

            lower = lower_reliability(payload["units"], payload["failures"], req["confidence"])
            return {
                **result,
                "lower": lower,
                "status": "Test lower bound meets target"
                if lower >= req["reliability"]
                else "Test lower bound below target",
                "method": "Exact one-sided binomial bound",
            }
        if kind == "system_allocation":
            return _allocation_assessment(result, req, settings, mission)
        if kind == "system":
            return _system_assessment(result, req, payload, mission)
        if kind != "life":
            return {**result, "status": "This analysis type is not assessed against the allocation"}
        from mission_workspace import source_from_run
        from system_reliability import distribution
        from system_uncertainty import propagate

        selected = run["view"]["selected"]
        src = source_from_run(run, selected)
        point = float(distribution(src).SF(xvals=mission, show_plot=False))
        result["point"] = point if math.isfinite(point) else None
        leaf = {"id": "part", "name": req["part"], "kind": "part", "source": src}
        meta, values = propagate(leaf, settings["unit"], np.array([mission]), req["confidence"])
        if (
            values is None
            or not 0 < point < 1
            or not np.isfinite(values).all()
            or values[0, 1] <= 0
        ):
            return {
                **result,
                "status": "Point estimate only · bound unavailable",
                "detail": "; ".join(meta["issues"]),
            }
        from scipy.stats import norm

        # One-sided lower bound, independent of the plot's two-sided CI setting.
        variance = float(values[0, 1])
        h = -math.log(point)
        log_h_upper = math.log(h) + float(norm.ppf(req["confidence"])) * math.sqrt(variance) / (
            point * h
        )
        lower = 0.0 if log_h_upper > 700 else math.exp(-math.exp(log_h_upper))
        return {
            **result,
            "lower": lower,
            "status": "Model lower bound meets target"
            if lower >= req["reliability"]
            else "Model lower bound below target",
            "method": "Approximate one-sided bound from saved MLE covariance",
            "model": selected,
        }
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        return {**result, "status": "Bound unavailable", "detail": str(exc)}


def _one_sided_lower(point: float, standard_error: float, confidence: float) -> float:
    """One-sided complementary-log-log lower bound, as for a part's model bound."""
    from scipy.stats import norm

    h = -math.log(point)
    log_h_upper = math.log(h) + float(norm.ppf(confidence)) * standard_error / (point * h)
    return 0.0 if log_h_upper > 700 else math.exp(-math.exp(log_h_upper))


def _allocation_assessment(result: Record, req: Record, settings: Record, mission: float) -> Record:
    """A System's own allocation carries its allocated target down unchanged."""
    matching = (
        math.isclose(settings.get("mission", -1), mission, rel_tol=1e-12)
        and settings.get("target", -1) >= req["reliability"] * 100 * (1 - 1e-12)
        and settings.get("confidence", -1) >= req["confidence"] * 100 * (1 - 1e-12)
    )
    return {
        **result,
        "status": "Allocates the allocated target"
        if matching
        else "Allocation inputs differ from allocated requirement",
    }


def _system_assessment(result: Record, req: Record, payload: Record, mission: float) -> Record:
    """A System's predicted reliability at the allocated operating life, with its lower bound."""
    if not math.isclose(float(payload["target"]), mission, rel_tol=1e-9):
        return {**result, "status": "Evaluated at a different operating life"}
    point = float(payload["reliability"])
    result["point"] = point
    uncertainty = payload.get("uncertainty") or {}
    se = uncertainty.get("target_standard_error")
    if uncertainty.get("status") != "available" or not se or not 0 < point < 1:
        return {
            **result,
            "status": "Point estimate only · bound unavailable",
            "detail": "; ".join(uncertainty.get("issues") or []),
        }
    lower = _one_sided_lower(point, float(se), req["confidence"])
    return {
        **result,
        "lower": lower,
        "status": "Predicted lower bound meets target"
        if lower >= req["reliability"]
        else "Predicted lower bound below target",
        "method": "Approximate one-sided bound from propagated fit covariance",
    }


def linked_work(doc: Record, allocation_run: Record, runs: list[Record]) -> list[Record]:
    from data_assets import KINDS, analysis_fingerprint
    from projects import fingerprint

    by_id = {r["id"]: r for r in runs}
    datasets = {d["id"]: d for d in doc["datasets"]}
    rows = []
    for a in doc["analyses"]:
        req = a.get("allocation_requirement") or {}
        if req.get("allocation_run_id") != allocation_run["id"]:
            continue
        run = by_id.get(a.get("last_run_id"))
        status = "Awaiting analysis or test results"
        if run:
            d = datasets[a["dataset_id"]]
            current = (
                analysis_fingerprint(d, a["settings"])
                if a["workspace"] in KINDS
                else fingerprint([], a["settings"])
            )
            if (
                run["fingerprint"] != current
                or requirement_changed(run, a)
                or run["view"] != a["view"]
            ):
                status = "Inputs changed · saved result retained"
            else:
                status = assessment(run)["status"]
        rows.append(
            {"Part": req["part"], "Work": a["name"], "Status": status, "analysis_id": a["id"]}
        )
    return rows


def requirement_rows(req: Record) -> list[tuple[str, str]]:
    return [
        ("Source system", req["system_name"]),
        ("Allocation run", req["allocation_run_id"]),
        *(
            [
                ("Allocation method", req["allocation_method"]["name"]),
                ("Method scope", req["allocation_method"]["scope"]),
            ]
            if req.get("allocation_method")
            else []
        ),
        ("Part / revision", req["part"] + " / " + (req["revision"] or "unspecified")),
        ("Installed instances", ", ".join(req["instances"])),
        ("Allocated reliability", f"{req['reliability']:.8%}"),
        ("Operating life", f"{req['mission']:g} {req['unit']}"),
        ("Part one-sided confidence", f"{req['confidence']:.8%}"),
        ("Overall demonstration confidence", f"{req['overall_confidence']:.6%}"),
        ("Conditions", req["conditions"]),
        ("Part pass criterion", req["criterion"]),
    ]


def assessment_rows(evaluated: Record) -> list[tuple[str, str]]:
    rows = [("Assessment", evaluated["status"])]
    for field, label in [
        ("target", "Allocated reliability"),
        ("confidence", "One-sided confidence"),
        ("point", "Point estimate"),
        ("lower", "One-sided reliability lower bound"),
    ]:
        if evaluated.get(field) is not None:
            rows.append((label, f"{evaluated[field]:.8%}"))
    rows += [
        (label, evaluated[field])
        for field, label in [("method", "Method"), ("model", "Model"), ("detail", "Limitations")]
        if evaluated.get(field)
    ]
    return rows
