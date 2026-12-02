"""Interpret life-fit evidence without confusing ranking with model adequacy."""

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite, sqrt
from typing import Any, Literal

import pandas as pd

from life_data import observation_totals
from life_gof import current_test, eligibility

REVIEW_LEVEL = 0.05
METRIC_GUIDE = (
    (
        "BIC — Bayesian information criterion",
        "Ranks fits to the same observations, balancing likelihood against model complexity. Lower is preferred; it is not a fit percentage or a pass mark.",
    ),
    (
        "Δ BIC",
        "Difference from the lowest BIC in this comparison. Zero marks the leading candidate, even when every candidate fits poorly.",
    ),
    (
        "AICc — corrected Akaike information criterion",
        "Another relative ranking, with a correction for small samples. It penalizes complexity differently and can favour a different model.",
    ),
    (
        "Log likelihood",
        "How well a model accounts for the recorded failures and censoring. Higher is better, but extra parameters can improve it without improving predictions.",
    ),
    (
        "Anderson–Darling",
        "Emphasizes discrepancies in the tails. The comparison table contains the library's descriptive statistic, not a calibrated p-value or a universal pass threshold.",
    ),
    (
        "Bootstrap KS and Pearson",
        "KS measures the largest cumulative-probability discrepancy; Pearson compares observed and expected bin counts. Simulations refit the family and preserve the confirmed censoring design.",
    ),
)
METRIC_SOURCES = (
    ("R: AIC and BIC", "https://stat.ethz.ch/R-manual/R-devel/library/stats/html/AIC.html"),
    ("NIST: Anderson–Darling", "https://www.itl.nist.gov/div898/handbook/eda/section3/eda35e.htm"),
    (
        "SciPy: refitted goodness-of-fit simulation",
        "https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.goodness_of_fit.html",
    ),
)


@dataclass(frozen=True)
class FitQuality:
    ranking: str
    test_status: str
    test_detail: str
    test_level: Literal["info", "warning"]
    coverage: str
    limits: tuple[str, ...]


def ranking_text(comparison: pd.DataFrame, selected: str, method: str) -> str:
    if method != "MLE":
        return "Fit scores are shown for least-squares estimates. Use maximum likelihood (MLE) before interpreting BIC or AICc as model-selection criteria."
    scores = comparison.loc[pd.to_numeric(comparison["BIC"], errors="coerce").map(isfinite)]
    if len(scores) < 2:
        return "Only one model has a usable BIC score. Fit other plausible distributions to compare candidates."
    scores = scores.sort_values("BIC")
    best = scores.iloc[0]
    tied = scores.loc[scores.BIC == best.BIC, "Model"].tolist()
    ranking = (
        f"Equal lowest BIC: {', '.join(tied)}."
        if len(tied) > 1
        else f"Lowest BIC among {len(scores)} fitted models: {best.Model}."
    )
    chosen = scores.loc[scores.Model == selected]
    if not chosen.empty and selected not in tied:
        ranking += f" Selected {selected} is {float(chosen.iloc[0].BIC - best.BIC):,.2f} higher."
    aicc = comparison.assign(AICc=pd.to_numeric(comparison["AICc"], errors="coerce"))
    aicc = aicc.loc[aicc.AICc.map(isfinite)].sort_values("AICc")
    if len(aicc) > 1 and aicc.iloc[0].Model not in tied:
        ranking += f" AICc instead favours {aicc.iloc[0].Model}; review both candidates."
    return ranking + " This compares candidates; it does not establish that any is adequate."


def _calibrated(rows: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    for row in rows:
        p = row.get("Bootstrap p-value")
        if (
            row.get("Test") == name
            and row.get("Status") == "Calibrated"
            and isinstance(p, (int, float))
            and isfinite(p)
            and 0 <= p <= 1
        ):
            return row
    return None


def test_interpretation(
    payload: dict[str, Any], selected: str
) -> tuple[str, str, Literal["info", "warning"]]:
    ks = _calibrated(payload["tests"], "Kolmogorov–Smirnov")
    pearson = _calibrated(payload["tests"], "Pearson chi-squared")
    if ks is None:
        return (
            f"Primary goodness-of-fit check unavailable for {selected}",
            "A calibrated KS result is unavailable. Review the test details and diagnostic plots.",
            "info",
        )
    p = float(ks["Bootstrap p-value"])
    replicates = int(payload["replicates"])
    se = sqrt(p * (1 - p) / (replicates + 1))
    detail = (
        f"KS bootstrap p = {p:.4g}; largest cumulative-probability discrepancy "
        f"{100 * float(ks['Statistic']):.1f} percentage points over the observed follow-up. "
        f"{replicates:,} refitted simulations (p-value resolution {1 / (replicates + 1):.4g}). "
    )
    if pearson is not None:
        detail += f"Pearson bootstrap p = {pearson['Bootstrap p-value']:.4g}. "
    else:
        detail += "The secondary Pearson check is unavailable. "
    detail += (
        "KS is the primary check at a 5% review threshold, separate from estimate confidence. "
        "A p-value is not the probability the model is correct; a large value does not prove fit."
    )
    if abs(p - REVIEW_LEVEL) <= 2 * se:
        return (
            f"Goodness-of-fit result near the review threshold for {selected}",
            detail
            + " Monte Carlo uncertainty spans the threshold; increase simulations and inspect the plots.",
            "warning",
        )
    if p < REVIEW_LEVEL:
        return (
            f"Evidence of mismatch for {selected}",
            detail
            + " Review the probability plot or censor-aware histogram before using this model's estimates.",
            "warning",
        )
    if pearson is not None and float(pearson["Bootstrap p-value"]) < REVIEW_LEVEL:
        return (
            f"Goodness-of-fit checks disagree for {selected}",
            detail
            + " Pearson flags differences in bin counts; inspect the histogram and test details.",
            "warning",
        )
    return (
        f"No mismatch detected by the primary check for {selected}",
        detail
        + " Small samples can miss differences; large samples can detect differences of little engineering importance.",
        "info",
    )


def assess_fit(
    comparison: pd.DataFrame,
    selected: str,
    data: pd.DataFrame,
    settings: Mapping[str, Any],
    view: Mapping[str, Any],
    input_key: str,
    estimates: Mapping[str, float],
) -> FitQuality:
    """Summarize only current, eligible evidence for the selected family."""
    design = view.get("gof_design", "Not specified")
    reason = eligibility(selected, data, settings, design)
    payload = current_test(view, selected, input_key)
    if reason:
        status, detail, level = (
            f"Goodness-of-fit check unavailable for {selected}",
            reason + " Use the diagnostic plots; model ranking alone does not establish fit.",
            "info",
        )
    elif payload is None:
        status, detail, level = (
            f"Goodness-of-fit check not run for current {selected} inputs",
            "Run the checks in Goodness of fit. "
            + (
                "Saved tests belong to another model, inputs, or test settings. "
                if view.get("gof_result")
                else ""
            )
            + "Probability plots and the censor-aware histogram help locate discrepancies.",
            "info",
        )
    else:
        status, detail, level = test_interpretation(payload, selected)
    total, failed, censored = observation_totals(data)
    end = float(data.Time.max())
    unit = settings.get("unit", "hours")
    coverage = (
        f"{failed:,} observed failures; {censored:,} of {total:,} units censored ({censored / total:.1%}). "
        f"Latest recorded observation: {end:,.6g} {unit}."
    )
    limits = []
    if censored:
        limits.append(
            "Censored units were still running at their last observation; their eventual failure times are unknown."
        )
    beyond = [
        f"{label} ({value:,.6g} {unit})"
        for label, value in estimates.items()
        if isfinite(value) and value > end
    ]
    if beyond:
        limits.append(
            "Extrapolated beyond observed follow-up: "
            + ", ".join(beyond)
            + ". These estimates depend on the assumed tail shape."
        )
    if failed < 10:
        limits.append("Fewer than 10 failures: parameter and life estimates may be imprecise.")
    return FitQuality(
        ranking_text(comparison, selected, settings.get("method", "MLE")),
        status,
        detail,
        level,
        coverage,
        tuple(limits),
    )
