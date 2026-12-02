"""Periodic renewal with intervening as-good-as-old repairs of a power-law NHPP."""

import math
from copy import deepcopy

import numpy as np
import pandas as pd

POLICY = "Periodic replacement with minimal repair"
SETTINGS = {
    "maintenance_policy": "Age replacement",
    "minimal_source": None,
    "minimal_alpha": 1000.0,
    "minimal_beta": 2.5,
    "minimal_scheduled_cost": 500.0,
    "minimal_repair_cost": 100.0,
    "minimal_interval": 750.0,
    "minimal_unit": "hours",
}
NOTES = [
    "Failures receive minimal repair (as good as old); age and failure intensity are unchanged by repair. Scheduled replacement at interval T restores as good as new. Comparable cycles repeat independently. The expected failure count per cycle is M(T)=(T/eta)^beta.",
    "Cost per operating time = [Cs + Cr M(T)] / T. Cs is the total scheduled replacement cost; Cr is the cost of each minimal repair, including monetized failure consequences. This is periodic replacement with minimal repair between renewals, not perfect corrective replacement or general imperfect repair.",
    "For beta > 1 the continuous optimum is eta [Cs / (Cr (beta-1))]^(1/beta). Without scheduled renewal the long-run rate is unbounded. For beta = 1 the infimum is Cr/eta; for beta < 1 it tends to zero as the horizon grows. Neither case has a finite optimum; the zero limit is a consequence of the indefinitely declining power-law assumption, not free operation.",
    "Savings compare the optimum with the entered current interval. Rates exclude replacement and repair duration from operating exposure; no calendar availability, resource constraints, discounting or uncertainty propagation is included.",
    "A saved growth model is a pinned power-law recurrent-event model, not a Weibull lifetime fit. Its extrapolation and reset on scheduled renewal must be physically justified. In particular, design-development reliability growth does not by itself establish an aging law suitable for recurring maintenance cycles.",
    "The reliability 0.9.0 optimal_replacement_time q=1 implementation uses cost_PM as the per-failure coefficient and cost_CM as the scheduled constant in its equation. This interface labels the costs by the actual event they pay for: Cr per minimal repair and Cs per scheduled replacement. Reference: https://reliability.readthedocs.io/en/latest/Optimal%20replacement%20time.html",
]


def source_from_run(run):
    from maintenance import number

    r = run["result"]
    m = r.get("model")
    if r.get("workspace") != "repairable" or not m:
        raise ValueError("Use a saved repairable-system power-law growth fit.")
    beta = number(m["beta"], "Saved growth exponent", 0.1, 100.0)
    logeta = math.log(m["reference"]) - m["log_mcf"] / beta
    if not math.log(1e-9) <= logeta <= math.log(1e15):
        raise ValueError("Saved characteristic age is outside the supported range.")
    return {
        "run_id": run["id"],
        "analysis_name": run["analysis_name"],
        "saved_at": run["created_at"],
        "model": r.get("method", "Crow–AMSAA MLE"),
        "alpha": math.exp(logeta),
        "beta": beta,
        "unit": run["settings"]["unit"],
        "data_hash": run["data_hash"],
        "history_scope": run["settings"].get("history_scope", "All systems"),
        "kind": "power-law NHPP",
    }


def saved_sources(runs):
    sources = {}
    seen = set()
    from source_tracking import latest_runs

    runs = latest_runs(runs)
    for run in runs:
        if run["analysis_id"] in seen:
            continue
        try:
            source = source_from_run(run)
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
        sources[source["run_id"]] = source
        seen.add(run["analysis_id"])
    return sources


def evaluate(interval, eta, beta, scheduled, repair):
    t = np.asarray(interval, dtype=float)
    logcount = beta * (np.log(t) - math.log(eta))
    lograte = np.logaddexp(math.log(scheduled), math.log(repair) + logcount) - np.log(t)
    if np.any(lograte > 690) or np.any(logcount > 690):
        raise ValueError("Maintenance projection is outside the supported numerical range.")
    return np.exp(lograte), np.exp(logcount)


def calculate(s):
    from maintenance import MaintenanceResult, number

    source = deepcopy(s.get("minimal_source"))
    unit = str(s["minimal_unit"]).strip()
    currency = str(s["currency"]).strip()
    if not unit or len(unit) > 50 or not currency or len(currency) > 20:
        raise ValueError("Enter short, nonempty time and currency labels.")
    if source and (source.get("kind") != "power-law NHPP" or source["unit"] != unit):
        raise ValueError("Use a saved power-law model with its original time unit.")
    eta = number(
        source["alpha"] if source else s["minimal_alpha"], "Characteristic age", 1e-9, 1e15
    )
    beta = number(source["beta"] if source else s["minimal_beta"], "Power-law exponent", 0.1, 100.0)
    cs = number(s["minimal_scheduled_cost"], "Scheduled replacement cost", 1e-9, 1e15)
    cr = number(s["minimal_repair_cost"], "Minimal repair cost", 1e-9, 1e15)
    current = number(s["minimal_interval"], "Current scheduled interval", 1e-9, 1e15)
    age = (
        eta * math.exp((math.log(cs) - math.log(cr) - math.log(beta - 1)) / beta)
        if beta > 1
        else None
    )
    baseline = None if beta > 1 else cr / eta if beta == 1 else 0.0
    rate = float(evaluate(age, eta, beta, cs, cr)[0]) if age is not None else baseline
    current_rate = float(evaluate(current, eta, beta, cs, cr)[0])
    savings = max(0.0, 100 * (current_rate - rate) / current_rate)
    notices = []
    if beta <= 1:
        notices.append(
            "No finite optimal schedule. The displayed limit assumes this power law continues indefinitely; evaluate a practical interval against maintenance requirements."
        )
    if beta < 1:
        notices.append(
            "A declining failure intensity approaches zero only in the infinite-horizon model; zero is a limiting rate, not a realizable finite schedule."
        )
    if source:
        notices.append(
            "Saved growth parameters assume scheduled replacement resets the process to age zero. Confirm that the history represents repeatable equipment aging."
        )
    rows = []
    for label, t in [("Current interval", current), ("Optimal periodic replacement", age)]:
        if t is None:
            continue
        cost, count = evaluate(t, eta, beta, cs, cr)
        rows.append(
            {
                "Policy": label,
                "Replacement age": t,
                "Cost per " + unit: float(cost),
                "Expected minimal repairs per cycle": float(count),
                "Expected cost per cycle": float(cs + cr * count),
            }
        )
    rows.append(
        {
            "Policy": "No scheduled renewal (long-run limit)",
            "Replacement age": None,
            "Cost per " + unit: baseline,
            "Expected minimal repairs per cycle": None,
            "Expected cost per cycle": None,
        }
    )
    anchors = [eta, current] + ([age] if age is not None else [])
    times = np.unique(np.r_[np.geomspace(min(anchors) * 0.05, max(anchors) * 2, 301), anchors])
    rates = evaluate(times, eta, beta, cs, cr)[0]
    r = MaintenanceResult(
        unit,
        currency,
        eta,
        beta,
        cs,
        cr,
        current,
        age,
        rate,
        baseline,
        savings,
        pd.DataFrame(rows),
        pd.DataFrame({"Replacement age": times, "Cost per " + unit: rates}),
        source,
        notices,
        policy=POLICY,
    )
    return r


def summary(r):
    return [
        ["Policy", POLICY],
        ["Time unit", r.unit],
        ["Currency / cost unit", r.currency],
        ["Power-law characteristic age (eta)", r.alpha],
        ["Power-law exponent (beta)", r.beta],
        ["Scheduled replacement cost", r.preventive_cost],
        ["Minimal repair cost per failure", r.corrective_cost],
        [
            "Optimal interval",
            r.optimal_interval if r.optimal_interval is not None else "No finite optimum",
        ],
        ["Minimum / limiting cost per operating " + r.unit, r.optimal_rate],
        ["Saving vs current interval (%)", r.savings_percent],
        [
            "No scheduled renewal: long-run cost rate",
            r.run_to_failure_rate if r.run_to_failure_rate is not None else "Unbounded",
        ],
    ]
