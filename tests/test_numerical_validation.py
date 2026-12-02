"""Independent closed-form references; no upstream reliability fitter as oracle."""

import itertools
import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mean_planning import ENDINGS, INTERVALS, bound
from planning import lower_reliability, required_units
from reliability_core.stress_units import convert_stress
from system_reliability import probability

pytestmark = pytest.mark.validation


@pytest.mark.parametrize(
    "reliability,confidence", [(0.5, 0.75), (0.9, 0.9), (0.95, 0.95), (0.999, 0.95)]
)
def test_zero_failure_plan_against_binomial_closed_form(reliability, confidence):
    # P(all pass | R) = R**n; the lower bound solves R**n = 1-confidence.
    expected = math.ceil(math.log1p(-confidence) / math.log(reliability))
    actual = required_units(reliability, confidence, 0)
    assert actual == expected
    assert lower_reliability(actual, 0, confidence) == pytest.approx(
        math.exp(math.log1p(-confidence) / actual), rel=1e-12
    )


def test_zero_failure_exposure_bound_against_exponential_closed_form():
    # Fixed exposure T: P(N=0) = exp(-T/MTBF), hence MTBF_lower = T/-log(alpha).
    result = bound(1000.0, 0, 0.95, ENDINGS[0], INTERVALS[0])
    assert result == pytest.approx(1000 / -math.log(0.05), rel=1e-12)


@pytest.mark.parametrize(
    "source,target,value,expected",
    [
        ("°C", "K", 0, 273.15),
        ("°F", "°C", 212, 100),
        ("lbf", "N", 1, 4.4482216152605),
        ("A/mm²", "A/cm²", 1, 100),
    ],
)
def test_unit_reference_values(source, target, value, expected):
    # SI definitions / NIST SP 811; tolerance is float arithmetic, not measurement uncertainty.
    assert float(convert_stress(value, source, target)) == pytest.approx(
        expected, rel=1e-12, abs=1e-12
    )


@given(
    st.lists(st.floats(min_value=0.0001, max_value=0.1), min_size=1, max_size=6),
    st.floats(min_value=0.1, max_value=100),
    st.data(),
)
@settings(max_examples=80 * (settings().max_examples // 100), deadline=None)
def test_system_threshold_against_enumerated_states(rates, time, data):
    k = data.draw(st.integers(min_value=1, max_value=len(rates)))
    survival = [math.exp(-rate * time) for rate in rates]
    expected = sum(
        math.prod(r if alive else 1 - r for r, alive in zip(survival, state, strict=True))
        for state in itertools.product((False, True), repeat=len(rates))
        if sum(state) >= k
    )
    actual, density = probability(
        [(np.asarray(r), np.asarray(rate * r)) for rate, r in zip(rates, survival, strict=True)], k
    )
    assert float(actual) == pytest.approx(expected, rel=1e-12, abs=1e-12)
    assert float(density) >= 0
