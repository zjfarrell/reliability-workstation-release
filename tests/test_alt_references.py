"""Two-stress exponential MLE has a closed-form oracle; see docs/VALIDATION.md."""

import math
from statistics import NormalDist

import pandas as pd
import pytest

from alt import fit_alt

pytestmark = pytest.mark.validation


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("time_scale", [1e-6, 1.0, 1e6])
@pytest.mark.parametrize("relationship", ["Exponential", "Power"])
def test_censored_exponential_alt_matches_exact_group_mles_and_information(
    grouped, time_scale, relationship
):
    data = pd.DataFrame(
        {
            "Time": [30.0, 70.0, 100.0, 15.0, 35.0, 50.0],
            "Status": ["Failed", "Failed", "Censored"] * 2,
            "Stress": [300.0] * 3 + [400.0] * 3,
            "Count": [2] * 6,
        }
    )
    data["Time"] *= time_scale
    if not grouped:
        data = data.loc[data.index.repeat(data["Count"])].reset_index(drop=True)
        data["Count"] = 1
    name = "Exponential / " + relationship
    model = fit_alt(data, [name], stress_unit="K").fits[name]
    # At each stress, censored exponential MLE = total exposure / failures.
    # Two coefficients exactly interpolate the two group means (100 and 50).
    if relationship == "Exponential":
        a = math.log(2) / (1 / 300 - 1 / 400)
        expected = {"a": a, "b": 100 * math.exp(-a / 300) * time_scale}
        weight = (1 / 350 - 1 / 400) / (1 / 300 - 1 / 400)
    else:
        n = math.log(0.5) / math.log(400 / 300)
        expected = {"a": 100 / 300**n * time_scale, "n": n}
        weight = math.log(350 / 400) / math.log(300 / 400)
    for parameter, value in expected.items():
        assert model.parameters[parameter] == pytest.approx(value, rel=1e-5)
    assert model.covariance is not None
    for stress, mean in [(300.0, 100.0), (400.0, 50.0)]:
        distribution = model.distribution(stress, 0.95)
        assert distribution.Lambda == pytest.approx(1 / (mean * time_scale), rel=1e-5)
    # Observed information for each log mean is its four observed failures.
    # The groups are independent, so interpolate their log-mean variances.
    life = 100**weight * 50 ** (1 - weight) * time_scale
    width = NormalDist().inv_cdf(0.975) * math.sqrt((weight**2 + (1 - weight) ** 2) / 4)
    for q in [0.01, 0.1, 0.5, 0.99]:
        point = -math.log1p(-q) * life
        actual = model.quantile_bounds(350.0, q, 0.95)
        assert actual == pytest.approx(
            (point * math.exp(-width), point, point * math.exp(width)), rel=2e-5
        )
