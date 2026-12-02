"""Generated invariants for the typed calculation boundary."""

import numpy as np
import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from reliability_core.estimates import confidence_label, parse_percentiles, validate_quantiles
from reliability_core.identity import identifier
from reliability_core.stress_units import (
    CUSTOM,
    STRESS_TYPES,
    convert_stress,
    infer_type,
    stress_label,
    unit_label,
)

pytestmark = pytest.mark.property


@given(st.lists(st.integers(min_value=1, max_value=9999), min_size=1, max_size=20))
@example(list(range(1, 21)))
def test_percentiles_are_unique_sorted_and_round_trip(integer_values):
    values = [value / 10000 for value in integer_values]
    expected = sorted(set(values))
    assert validate_quantiles(values) == expected
    actual = parse_percentiles(", ".join(f"B{100 * v:.15g}%" for v in values))
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-15)


@given(
    st.sampled_from(list(STRESS_TYPES.values())),
    st.lists(st.floats(min_value=1, max_value=1e6), min_size=1, max_size=30),
    st.data(),
)
def test_converting_and_reversing_preserves_values(units, values, data):
    source = data.draw(st.sampled_from(units))
    target = data.draw(st.sampled_from(units))
    restored = convert_stress(convert_stress(values, source, target), target, source)
    np.testing.assert_allclose(restored, values, rtol=2e-12, atol=2e-10)


@pytest.mark.parametrize(
    "values",
    [[], [0], [1], [-0.1], [1.1], [float("nan")], [float("inf")], [[0.5]], [0.5] * 21, ["invalid"]],
)
def test_invalid_percentiles_fail_explicitly(values):
    with pytest.raises(ValueError, match="percentiles"):
        validate_quantiles(values)


def test_percentile_controls_and_labels():
    assert parse_percentiles("B10; 50% 90") == [0.1, 0.5, 0.9]
    assert parse_percentiles("b10; b50 b90") == [0.1, 0.5, 0.9]
    np.testing.assert_allclose(convert_stress(["1", "2.5"], "kV", "V"), [1000, 2500])
    assert confidence_label(0.975) == "97.5%"
    with pytest.raises(ValueError, match="percentiles"):
        parse_percentiles("banana")
    with pytest.raises(ValueError, match="same stress type"):
        convert_stress([1], "V", "K")
    assert infer_type("K") == "Temperature"
    assert infer_type("unknown") == "Custom"
    assert unit_label({"stress_unit": "V"}) == "V"
    assert unit_label({"stress_unit2": CUSTOM, "stress_custom_unit2": "rpm"}, True) == "rpm"
    assert unit_label({"stress_unit": CUSTOM}) == CUSTOM
    assert stress_label({"stress_unit": CUSTOM, "stress_name": ""}) == "Stress"
    assert stress_label({"stress_unit": "V"}) == "Stress (V)"
    assert stress_label({"stress_unit": "V", "stress_name": "Voltage"}) == "Voltage (V)"
    assert (
        stress_label({"stress_unit2": "K", "stress_name2": "Temperature"}, True)
        == "Temperature (K)"
    )
    first, second = identifier(), identifier()
    assert first != second
    assert len(first) == 32
    assert int(first, 16) >= 0
