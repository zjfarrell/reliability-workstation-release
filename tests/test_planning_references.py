"""Independent planning oracles; sources and tolerances: docs/VALIDATION.md."""

import math
from fractions import Fraction

import pandas as pd
import pytest

from mean_planning import calculate_mean
from planning import PLAN_SETTINGS, lower_reliability, required_units
from sequential_planning import calculate_sequential

pytestmark = pytest.mark.validation


def binomial_tail(n: int, failures: int, reliability: Fraction) -> Fraction:
    """Exact finite sum, independent of scipy's beta/binomial implementations."""
    return sum(
        (
            math.comb(n, k) * (1 - reliability) ** k * reliability ** (n - k)
            for k in range(failures + 1)
        ),
        start=Fraction(0),
    )


@pytest.mark.parametrize(
    "reliability,confidence,failures",
    [
        (Fraction(9, 10), Fraction(9, 10), 1),
        (Fraction(19, 20), Fraction(19, 20), 2),
        (Fraction(1, 2), Fraction(3, 4), 3),
        (Fraction(99, 100), Fraction(9, 10), 5),
        (Fraction(1, 2), Fraction(247, 256), 1),  # Exact equality at n=8.
    ],
)
def test_failure_allowed_plan_is_minimal_by_exact_enumeration(reliability, confidence, failures):
    expected = next(
        n
        for n in range(failures + 1, 2000)
        if binomial_tail(n, failures, reliability) <= 1 - confidence
    )
    assert required_units(float(reliability), float(confidence), failures) == expected


@pytest.mark.parametrize("n,failures,confidence", [(25, 2, 0.9), (100, 5, 0.95), (50, 1, 0.999999)])
def test_reliability_bound_inverts_the_independent_finite_sum(n, failures, confidence):
    lower = lower_reliability(n, failures, confidence)
    tail = float(binomial_tail(n, failures, Fraction(lower)))
    assert tail == pytest.approx(1 - confidence, rel=2e-10, abs=1e-15)
    assert binomial_tail(n, failures, Fraction(lower - 1e-6)) < 1 - confidence
    assert binomial_tail(n, failures, Fraction(lower + 1e-6)) > 1 - confidence
    assert lower_reliability(n, n, confidence) == 0


def poisson_tail(mean: float, count: int) -> float:
    return math.exp(-mean) * sum(mean**k / math.factorial(k) for k in range(count + 1))


def poisson_root(count: int, tail: float) -> float:
    """Invert a finite Poisson sum without chi-square/gamma distribution code."""
    lo, hi = 0.0, 100.0
    assert poisson_tail(hi, count) < tail
    for _ in range(100):
        mid = (lo + hi) / 2
        if poisson_tail(mid, count) > tail:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@pytest.mark.parametrize("ending", ["Fixed exposure", "Fixed failure count"])
@pytest.mark.parametrize(
    "interval,sides", [("One-sided lower bound", 1), ("Two-sided interval", 2)]
)
@pytest.mark.parametrize("failures", [1, 4, 10])
def test_mean_life_stopping_rules_and_intervals_against_poisson_sums(
    ending, interval, sides, failures
):
    exposure, confidence = 10000.0, 0.9
    setup = {
        **PLAN_SETTINGS,
        "mean_solve": "Mean-life lower bound",
        "mean_exposure": exposure,
        "mean_failures": failures,
        "mean_confidence": confidence * 100,
        "mean_ending": ending,
        "mean_interval": interval,
    }
    # At the rth event, the waiting-time survival is P(N(t) <= r-1).
    count = failures if ending == "Fixed exposure" else failures - 1
    expected_lower = exposure / poisson_root(count, (1 - confidence) / sides)
    result = calculate_mean(setup)
    assert result.lower == pytest.approx(expected_lower, rel=2e-12)
    assert result.point_estimate == exposure / failures
    if sides == 2:
        expected_upper = exposure / poisson_root(failures - 1, 1 - (1 - confidence) / 2)
        assert result.upper == pytest.approx(expected_upper, rel=2e-12)
    else:
        assert result.upper is None
    required = calculate_mean({**setup, "mean_solve": "Total exposure", "mean_target": 1000.0})
    assert required.exposure == pytest.approx(exposure * 1000 / expected_lower, rel=2e-12)


@pytest.mark.parametrize(
    "failures,lower_factor,upper_factor",
    [(1, 0.1795, 39.4978), (4, 0.3906, 3.6702), (10, 0.5438, 2.0853)],
)
def test_published_nist_95_percent_mtbf_factors(failures, lower_factor, upper_factor):
    result = calculate_mean(
        {
            **PLAN_SETTINGS,
            "mean_solve": "Mean-life lower bound",
            "mean_exposure": 10000.0,
            "mean_failures": failures,
            "mean_confidence": 95.0,
            "mean_interval": "Two-sided interval",
        }
    )
    # Allow one displayed decimal unit: the 1-failure upper entry is truncated.
    # The independent finite-sum tests above retain their 2e-12 tolerance.
    assert result.point_estimate is not None and result.upper is not None
    assert result.lower / result.point_estimate == pytest.approx(lower_factor, abs=0.0001)
    assert result.upper / result.point_estimate == pytest.approx(upper_factor, abs=0.0001)


def test_published_nist_sequential_integer_boundaries():
    result = calculate_sequential({**PLAN_SETTINGS, "seq_horizon": 109})
    expected = {
        1: (None, None),
        2: (None, 2),
        19: (None, 2),
        20: (None, 3),
        23: (None, 3),
        24: (0, 3),
        26: (0, 3),
        58: (1, 4),
        83: (2, 5),
        109: (3, 6),
    }
    for n, limits in expected.items():
        for actual, expected_limit in zip(result.boundaries.iloc[n, 1:], limits, strict=True):
            assert pd.isna(actual) if expected_limit is None else actual == expected_limit


def test_sequential_boundaries_against_exact_likelihood_products():
    result = calculate_sequential({**PLAN_SETTINGS, "seq_horizon": 109})
    # NIST's extended table has inconsistent reject entries at 49, 74 and 100.
    # Enumerate every possible count using exact probabilities, not rounded lines.
    for n in range(1, 110):
        ratios = [Fraction(10) ** f * Fraction(10, 11) ** (n - f) for f in range(n + 1)]
        accept = max(
            (f for f, ratio in enumerate(ratios) if ratio <= Fraction(2, 19)), default=None
        )
        reject = next((f for f, ratio in enumerate(ratios) if ratio >= 18), None)
        for actual, expected in zip(result.boundaries.iloc[n, 1:], [accept, reject], strict=True):
            assert pd.isna(actual) if expected is None else actual == expected


@pytest.mark.parametrize(
    "outcomes",
    ["P" * 24 + "F" * 10, "FF" + "P" * 30, "PFPF", "P" * 13 + "F" + "P" * 17 + "F" + "P" * 5 + "F"],
)
def test_sequential_decision_against_exact_likelihood_products(outcomes):
    ratio = Fraction(1)
    stop, decision = None, "Continue"
    for n, outcome in enumerate(outcomes, 1):
        ratio *= Fraction(10) if outcome == "F" else Fraction(10, 11)
        if ratio <= Fraction(2, 19):
            stop, decision = n, "Accept"
            break
        if ratio >= 18:
            stop, decision = n, "Reject"
            break
    result = calculate_sequential({**PLAN_SETTINGS, "seq_outcomes": " ".join(outcomes)})
    assert (result.stop_at, result.decision) == (stop, decision)
    assert result.tested == (stop or len(outcomes))
    assert result.failures == outcomes[: result.tested].count("F")
    if stop:
        assert (result.history.Decision.iloc[stop:] == "After stop (excluded)").all()
