"""Independent delta-method reference cases and the saved-result contract."""

import io
import json
from copy import deepcopy
from typing import Any

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader
from scipy.stats import expon, gamma, lognorm, norm, weibull_min

import system_reliability as system
from snapshots import pack, table, unpack
from system_uncertainty import bounds, propagate, survival_gradient


def source(model="Exponential", identity="one", parameters=None) -> dict[str, Any]:
    default = {
        "Weibull": dict(alpha=1000.0, beta=1.8, alpha_SE=80.0, beta_SE=0.15, Cov_alpha_beta=3.0),
        "Exponential": dict(Lambda=0.001, Lambda_SE=0.0001),
        "Lognormal": dict(mu=7.0, sigma=0.7, mu_SE=0.1, sigma_SE=0.06, Cov_mu_sigma=-0.002),
        "Gamma": dict(alpha=700.0, beta=1.4, alpha_SE=50.0, beta_SE=0.1, Cov_alpha_beta=-2.0),
        "Loglogistic": dict(alpha=1000.0, beta=2.0, alpha_SE=90.0, beta_SE=0.2, Cov_alpha_beta=4.0),
    }
    empty = table(pd.DataFrame())
    return {
        "run_id": identity + "-run",
        "analysis_id": identity + "-analysis",
        "analysis_name": identity,
        "saved_at": "2026-10-04T00:00:00Z",
        "data_hash": identity + "-data",
        "dataset_id": identity + "-dataset",
        "kind": "life",
        "model": model,
        "unit": "hours",
        "settings": {"unit": "hours"},
        "view": {},
        "payload": {
            "schema": 1,
            "confidence": 0.95,
            "notices": [],
            "comparison": empty,
            "empirical": {k: [] for k in ["xvals", "SF", "SF_lower", "SF_upper"]},
            "fits": {
                model: {
                    "parameters": parameters or default[model],
                    "results": empty,
                    "quantiles": empty,
                    "method": "Maximum Likelihood Estimation (MLE)",
                }
            },
        },
    }


def leaf(src, name="part"):
    return {"id": name, "name": name, "kind": "part", "source": src}


def tree(*sources, kind="series", k=1):
    return {
        "id": "root",
        "name": "System",
        "kind": kind,
        "k": k,
        "children": [leaf(src, str(i)) for i, src in enumerate(sources)],
    }


def calculate(configuration, **settings):
    return system.calculate(
        {**system.SETTINGS, "tree": configuration, **settings},
        {**system.VIEW, "mission": 800.0, "horizon": 2000.0},
    )


@pytest.mark.validation
@pytest.mark.parametrize("shared", [True, False])
def test_series_exponential_closed_form_with_shared_or_independent_evidence(shared):
    first = source()
    second = deepcopy(first) if shared else source(identity="two")
    second["run_id"] = "presentation-only-save"  # New snapshot does not create new evidence.
    result = calculate(tree(first, second))
    meta = result.uncertainty
    assert meta["status"] == "available"
    r, t, rate, se = np.exp(-1.6), 800, 0.001, 0.0001
    variance = (4 if shared else 2) * (t * r * se) ** 2
    assert meta["target_standard_error"] ** 2 == pytest.approx(variance, rel=1e-12)
    width = norm.ppf(0.975) * np.sqrt(variance) / (r * -np.log(r))
    assert meta["target_lower"] == pytest.approx(np.exp(-1.6 * np.exp(width)))
    assert meta["target_upper"] == pytest.approx(np.exp(-1.6 * np.exp(-width)))
    assert len(meta["groups"]) == (1 if shared else 2)
    for row in result.quantiles.to_dict("records"):
        expected = -np.log1p(-row["Failed fraction"]) / (2 * rate)
        relative_se = se / rate if shared else se / (np.sqrt(2) * rate)
        assert row["Life"] == pytest.approx(expected)
        assert row["Lower life"] == pytest.approx(expected * np.exp(-norm.ppf(0.975) * relative_se))
        assert row["Upper life"] == pytest.approx(expected * np.exp(norm.ppf(0.975) * relative_se))


@pytest.mark.validation
@pytest.mark.parametrize("kind,k", [("series", 1), ("parallel", 1), ("koon", 2)])
def test_nested_logic_variance_against_independent_finite_differences(kind, k):
    first, second = source("Weibull"), source("Exponential", "two")
    configuration = tree(first, second, deepcopy(first), kind=kind, k=k)
    # Nested branch with another instance sharing the same fit.
    configuration["children"][1] = {
        "id": "nested",
        "name": "Branch",
        "kind": "parallel",
        "children": [leaf(second, "other"), leaf(deepcopy(first), "shared")],
    }
    times = np.array([100.0, 800.0, 1500.0])
    meta, values = propagate(configuration, "hours", times, 0.95)
    assert meta["status"] == "available" and values is not None
    gradients = []
    for model, parameter, step in [
        ("Weibull", "alpha", 0.01),
        ("Weibull", "beta", 1e-5),
        ("Exponential", "Lambda", 1e-8),
    ]:
        predictions = []
        for sign in [-1, 1]:
            changed = deepcopy(configuration)
            for node in system.walk(changed):
                if node["kind"] == "part" and node["source"]["model"] == model:
                    node["source"]["payload"]["fits"][model]["parameters"][parameter] += sign * step
            predictions.append(
                system.evaluate(changed, times, system.evaluators(changed, "hours"))[0]
            )
        gradients.append((predictions[1] - predictions[0]) / (2 * step))
    cov = np.array([[80**2, 3, 0], [3, 0.15**2, 0], [0, 0, 0.0001**2]])
    expected = np.einsum("ij,jk,ik->i", np.array(gradients).T, cov, np.array(gradients).T)
    # Tiny near-certain parallel failure probabilities lose precision on subtraction.
    np.testing.assert_allclose(values[:, 1], expected, rtol=1e-7, atol=1e-18)


@pytest.mark.parametrize(
    "family,params",
    [
        ("Weibull", [1000, 1.8]),
        ("Exponential", [0.001]),
        ("Lognormal", [7, 0.7]),
        ("Gamma", [700, 1.4]),
        ("Loglogistic", [1000, 2]),
    ],
)
def test_source_derivatives_against_independent_sf(family, params):
    times = np.array([10.0, 300.0, 1000.0, 5000.0])

    def sf(p):
        if family == "Weibull":
            return weibull_min.sf(times, p[1], scale=p[0])
        if family == "Exponential":
            return expon.sf(times, scale=1 / p[0])
        if family == "Lognormal":
            return lognorm.sf(times, p[1], scale=np.exp(p[0]))
        if family == "Gamma":
            return gamma.sf(times, p[1], scale=p[0])
        return 1 / (1 + (times / p[0]) ** p[1])

    p = np.array(params, dtype=float)
    r, g = survival_gradient(family, p, times)
    np.testing.assert_allclose(r, sf(p), rtol=1e-12)
    for j in range(len(p)):
        step = p[j] * 1e-5
        delta = np.zeros(len(p))
        delta[j] = step
        np.testing.assert_allclose(
            g[:, j], (sf(p + delta) - sf(p - delta)) / (2 * step), rtol=1e-6, atol=1e-10
        )
    result = calculate(leaf(source(family)))
    assert result.uncertainty["status"] == "available"
    assert (
        result.uncertainty["target_lower"] < result.reliability < result.uncertainty["target_upper"]
    )


@pytest.mark.parametrize("dual", [False, True])
@pytest.mark.parametrize("family", ["Weibull", "Lognormal", "Exponential"])
def test_alt_shared_fit_different_use_conditions_preserves_full_covariance(family, dual):
    from test_mission_workspace import run_for

    from alt import ALT_SETTINGS, ALT_VIEW, DUAL_SETTINGS, DUAL_VIEW, ALTAnalysis, ALTModel
    from mission_workspace import source_from_run

    relationship = "Power Exponential" if dual else "Exponential"
    parameters = {"a": 1200.0, "c": 100.0, "n": -0.3} if dual else {"a": 1200.0, "b": 100.0}
    if family != "Exponential":
        parameters["beta" if family == "Weibull" else "sigma"] = 1.8 if family == "Weibull" else 0.7
    size = len(parameters)
    scales = np.array(
        [20.0, 4.0] + ([0.02] if dual else []) + ([0.06] if family != "Exponential" else [])
    )
    covariance = np.outer(scales, scales) * (np.eye(size) * 0.8 + 0.2)
    name = family + " / " + relationship
    fitted = ALTModel(name, parameters, covariance, pd.DataFrame(), pd.DataFrame(), "Reference")
    result = ALTAnalysis(
        {name: fitted}, pd.DataFrame(), [], 0.95, "°C", stress_unit2="%RH" if dual else None
    )
    src = source_from_run(
        run_for(result, DUAL_SETTINGS if dual else ALT_SETTINGS, DUAL_VIEW if dual else ALT_VIEW),
        name,
    )
    other = deepcopy(src)
    other["view"]["use_stress"] = 50.0
    other["run_id"] = "new-view"
    configuration = tree(src, other)
    t = np.array([800.0])
    meta, propagated = propagate(configuration, "hours", t, 0.95)
    assert meta["status"] == "available" and propagated is not None
    assert len(meta["groups"]) == 1
    gradients = []
    for parameter, value in parameters.items():
        delta = abs(value) * 1e-5
        predictions = []
        for sign in [-1, 1]:
            changed = deepcopy(configuration)
            for node in changed["children"]:
                node["source"]["payload"]["fits"][name]["parameters"][parameter] += sign * delta
            predictions.append(
                system.evaluate(changed, t, system.evaluators(changed, "hours"))[0][0]
            )
        gradients.append((predictions[1] - predictions[0]) / (2 * delta))
    g = np.asarray(gradients)
    assert propagated[0, 1] == pytest.approx(g @ covariance @ g, rel=1e-6)


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "zero",
        "negative_se",
        "indefinite",
        "nonsymmetric",
        "least_squares",
        "shifted",
        "compound",
        "overlap",
        "overlap_dataset",
        "overlap_analysis",
    ],
)
def test_incomplete_or_dependent_covariance_never_produces_partial_intervals(problem):
    src = source("Weibull")
    other = source("Weibull", "other")
    fit = src["payload"]["fits"]["Weibull"]
    if problem == "missing":
        del fit["parameters"]["Cov_alpha_beta"]
    elif problem == "zero":
        fit["parameters"].update(alpha_SE=0, beta_SE=0, Cov_alpha_beta=0)
    elif problem == "negative_se":
        fit["parameters"]["alpha_SE"] = -1
    elif problem == "indefinite":
        fit["parameters"]["Cov_alpha_beta"] = 10000
    elif problem == "nonsymmetric":
        from system_uncertainty import _covariance

        with pytest.raises(ValueError, match="positive definite"):
            _covariance([[1, 0.1], [0.2, 1]], 2, set())
        return
    elif problem == "least_squares":
        fit["method"] = "Least Squares Estimation (RRX)"
    elif problem in {"shifted", "compound"}:
        src["model"] = "Weibull 3P" if problem == "shifted" else "Weibull mixture"
        src["payload"]["fits"][src["model"]] = fit
    elif problem == "overlap":
        other["data_hash"] = src["data_hash"]
        other["payload"]["fits"]["Weibull"]["parameters"]["alpha"] = 1200
    elif problem == "overlap_dataset":
        other["dataset_id"] = src["dataset_id"]
    else:
        other["analysis_id"] = src["analysis_id"]
    meta, values = propagate(tree(src, other), "hours", np.array([800.0]), 0.95)
    assert meta["status"] == "unavailable" and meta["issues"] and values is None


@pytest.mark.parametrize(
    "family,setting,parameter,se",
    [
        ("Weibull", "force_beta", "beta", "beta_SE"),
        ("Lognormal", "lognormal_sigma", "sigma", "sigma_SE"),
    ],
)
def test_fixed_parameter_requires_recorded_constraint(family, setting, parameter, se):
    src = source(family)
    p = src["payload"]["fits"][family]["parameters"]
    p[se] = 0
    p["Cov_alpha_beta" if family == "Weibull" else "Cov_mu_sigma"] = 0
    assert calculate(leaf(src)).uncertainty["status"] == "unavailable"
    src["settings"][setting] = p[parameter]
    assert calculate(leaf(src)).uncertainty["status"] == "available"


def test_confidence_units_snapshots_and_legacy_results():
    configuration = tree(source(), source("Weibull", "two"))
    result = calculate(configuration)
    high_confidence = calculate(configuration, confidence=99)
    assert high_confidence.uncertainty["target_lower"] < result.uncertainty["target_lower"]
    assert high_confidence.uncertainty["target_upper"] > result.uncertainty["target_upper"]
    days = system.calculate(
        {**system.SETTINGS, "tree": configuration, "unit": "days"},
        {**system.VIEW, "mission": 800 / 24, "horizon": 2000 / 24},
    )
    assert days.uncertainty["target_lower"] == pytest.approx(result.uncertainty["target_lower"])
    np.testing.assert_allclose(days.quantiles["Lower life"] * 24, result.quantiles["Lower life"])
    saved = json.loads(json.dumps(pack(result), allow_nan=False))
    restored = unpack(saved)
    assert restored.uncertainty == result.uncertainty
    np.testing.assert_allclose(restored.curves, result.curves, equal_nan=True)
    assert len(system.chart(restored).to_dict()["data"]) == 3
    assert len(system.chart(restored, show_ci=False).to_dict()["data"]) == 1
    assert len(system.chart(restored, "Hazard / failure rate").to_dict()["data"]) == 1
    for view in ["Failure probability (CDF)", "Cumulative hazard"]:
        assert len(system.chart(restored, view).to_dict()["data"]) == 3
    saved.pop("uncertainty")
    for key in ["curves", "quantiles"]:
        frame = (
            result.curves[["Time", "R", "F", "f", "h", "H", "FIT"]]
            if key == "curves"
            else result.quantiles[["Failed fraction", "Life"]]
        )
        saved[key] = table(frame)
    old = unpack(saved)
    assert not hasattr(old, "uncertainty")
    assert len(system.chart(old).to_dict()["data"]) == 1
    with pytest.raises(ValueError, match="Confidence level"):
        calculate(configuration, confidence=100)


def test_unsupported_source_keeps_point_estimate_and_report_explains_gap():
    src = source("Weibull")
    src["payload"]["fits"]["Weibull"]["parameters"].pop("alpha_SE")
    result = calculate(leaf(src))
    assert result.uncertainty["status"] == "unavailable" and result.reliability > 0
    assert "R_lower" not in result.curves
    assert "Lower life" not in result.quantiles
    assert "contributions" not in result.uncertainty
    summary, _, _, notes = system.report_sections({"result": pack(result), "view": system.VIEW})
    assert "Interval availability" in summary.Measure.tolist()
    assert any("unavailable" in note for note in notes)


def test_report_contains_frozen_intervals_and_variance_shares():
    from test_mission_workspace import run_for

    from reports import build_report

    result = calculate(tree(source(), source("Weibull", "two")))
    run = run_for(result, system.SETTINGS, system.VIEW)
    html, pdf = build_report("System uncertainty", [run])
    assert b"Reliability interval" in html and b"Lower life" in html
    assert b"Sources of estimation uncertainty" in html
    text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    assert "Reliability interval" in text
    assert "Variance share" in text


def test_rounded_tails_do_not_claim_zero_width_certainty():
    low, high = bounds(np.array([0.0, 1.0, 1e-200]), np.array([0.0, 0.0, 0.0]), 0.95)
    assert np.isnan(low).all() and np.isnan(high).all()


def test_gamma_large_shape_derivative_resolves_narrow_transition():
    # At the mean, the large-shape Gamma tends to Normal(shape, shape).
    shape = 1e8
    _, gradient = survival_gradient("Gamma", np.array([1.0, shape]), np.array([shape]))
    assert gradient[0, 1] == pytest.approx(1 / np.sqrt(2 * np.pi * shape), rel=1e-5)


@pytest.mark.parametrize(
    "covariance,fixed",
    [
        (None, set()),
        ([[1]], set()),
        ([[np.nan, 0], [0, 1]], set()),
        ([[0, 0], [0, 0]], {0, 1}),
        ([[-1, 0], [0, 1]], {0}),
        ([[1, 0.1], [0.1, 0]], {1}),
        ([[1, 1], [1, 1]], set()),
    ],
)
def test_corrupt_or_singular_covariance_is_not_certainty(covariance, fixed):
    from system_uncertainty import _covariance

    with pytest.raises(ValueError, match="covariance"):
        _covariance(covariance, 2, fixed)


@pytest.mark.parametrize(
    "parameters",
    [
        {"Lambda": -0.001, "Lambda_SE": 0.0001},
        {"Lambda": np.nan, "Lambda_SE": 0.0001},
        {"Lambda": 0.001, "Lambda_SE": np.inf},
    ],
)
def test_invalid_saved_parameters_disable_uncertainty(parameters):
    meta, value = propagate(leaf(source(parameters=parameters)), "hours", np.array([10.0]), 0.95)
    assert meta["status"] == "unavailable" and value is None


def test_probability_endpoints_and_empty_quantiles_are_explicit():
    from system_uncertainty import attach, contribution_rows

    configuration = leaf(source(parameters={"Lambda": 1.0, "Lambda_SE": 0.1}))
    result = calculate(configuration)
    assert result.uncertainty["target_lower"] is None
    assert result.uncertainty["target_upper"] is None
    assert contribution_rows(result.uncertainty)[0]["Variance share (%)"] is None
    json.dumps(pack(result), allow_nan=False)
    result.quantiles = pd.DataFrame()
    attach(result, system.evaluators(configuration, "hours"))
    assert result.quantiles.empty
    assert contribution_rows({"status": "unavailable"}) == []
    for family, params in [
        ("Weibull", [1000, 1.8]),
        ("Gamma", [700, 1.4]),
        ("Lognormal", [7, 0.7]),
        ("Loglogistic", [1000, 2]),
        ("Exponential", [0.001]),
    ]:
        r, g = survival_gradient(family, np.array(params), np.array([0.0, 1e-12, 1e8]))
        assert r[0] == 1 and np.all(g[0] == 0)
        assert np.isfinite(g).all()


def test_changed_distribution_contract_does_not_silently_attach_wrong_bands(monkeypatch):
    from system_uncertainty import survival_gradient as original

    def changed(*args):
        r, g = original(*args)
        return r * 0.9, g

    monkeypatch.setattr("system_uncertainty.survival_gradient", changed)
    result = calculate(leaf(source()))
    assert result.reliability == pytest.approx(np.exp(-0.8))
    assert result.uncertainty["status"] == "unavailable"
    assert "R_lower" not in result.curves
    assert "contributions" not in result.uncertainty
    assert "does not match" in result.uncertainty["issues"][0]


def test_unresolved_derivatives_disable_intervals_without_losing_point_result(monkeypatch):
    def unavailable(*_args):
        raise ValueError("Survival derivatives exceed the numerical range.")

    monkeypatch.setattr("system_uncertainty.survival_gradient", unavailable)
    result = calculate(leaf(source()))
    assert result.uncertainty["status"] == "unavailable"
    assert result.reliability == pytest.approx(np.exp(-0.8))
