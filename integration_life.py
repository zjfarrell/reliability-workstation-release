"""Complete Life Data fit, plot, estimate and explicitly requested GOF adapter."""

import json
from copy import deepcopy
from dataclasses import asdict
from math import isfinite
from typing import Any, cast

import numpy as np
import pandas as pd

import analysis
import life_diagnostics
import life_gof
import life_plots
import projects
from adjusted_weibull import quantile_table
from estimates import CI_ORIENTATIONS, parse_percentiles
from fit_quality import METRIC_GUIDE, assess_fit
from fitting import FIT_DEFAULTS, METHODS, OPTIMIZERS
from life_data import rows_frame, with_counts
from models import MODEL_SPECS
from result_records import EVIDENCE_FIELDS, ORIGINS
from snapshots import pack, table, unpack

FIT_KEYS = ["rows", "unit", "models", "confidence", *FIT_DEFAULTS]


def configuration():
    return {
        "values": {
            **deepcopy(projects.DEFAULT_SETTINGS),
            **{k: deepcopy(v) for k, v in projects.DEFAULT_VIEW.items() if k != "gof_result"},
            "rows": with_counts(analysis.sample_data()).to_dict("records"),
            "gof_request": "",
            "engineering_evidence": {
                "origin": "Synthetic",
                "reference": "Demonstration observations",
                **{k: "" for k in EVIDENCE_FIELDS if k != "reference"},
            },
        },
        "models": list(MODEL_SPECS),
        "model_specs": {
            key: {"curve_ci": value.curve_ci, "compound": bool(value.compound)}
            for key, value in MODEL_SPECS.items()
        },
        "plots": life_plots.PLOT_VIEWS,
        "diagnostic_views": life_plots.DIAGNOSTIC_VIEWS,
        "ci_views": sorted(life_plots.CI_VIEWS),
        "methods": METHODS,
        "optimizers": list(OPTIMIZERS),
        "fit_keys": FIT_KEYS,
        "evidence_fields": EVIDENCE_FIELDS,
        "origins": ORIGINS,
        "metric_guide": METRIC_GUIDE,
    }


def evaluate(request):
    config = configuration()
    supplied = request.get("settings", {})
    if not isinstance(supplied, dict) or set(supplied) - set(config["values"]):
        raise ValueError("Unsupported Life Data settings.")
    settings: dict[str, Any] = {**deepcopy(config["values"]), **deepcopy(supplied)}
    for key, default in config["values"].items():
        value = settings[key]
        if isinstance(default, bool) and type(value) is not bool:
            raise ValueError(f"{key}: choose on or off.")
        if isinstance(default, (float, int)) and not isinstance(default, bool):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not isfinite(value)
            ):
                raise ValueError(f"{key}: enter a finite number.")
        if isinstance(default, str) and (
            not isinstance(value, str) or len(value) > (500000 if key == "gof_request" else 2000)
        ):
            raise ValueError(f"{key}: enter supported text.")
    for key in ["force_beta", "normal_sigma", "lognormal_sigma"]:
        value = settings[key]
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not isfinite(value)
            or value <= 0
        ):
            raise ValueError(f"{key}: enter a positive number or leave blank.")
    for key, choices in [
        ("unit", ["hours", "cycles", "days", "months", "years", "minutes", "seconds", "fraction"]),
        ("method", METHODS),
        ("optimizer", OPTIMIZERS),
        ("plot_view", life_plots.PLOT_VIEWS),
        ("ci_orientation", CI_ORIENTATIONS),
        ("gof_design", ["Not specified", "Common fixed end"]),
    ]:
        if settings[key] not in choices:
            raise ValueError(f"{key}: choose a supported option.")
    if (
        not isinstance(settings["models"], list)
        or not settings["models"]
        or any(m not in MODEL_SPECS for m in settings["models"])
    ):
        raise ValueError("Choose one or more distributions to fit.")
    if not 0 < settings["confidence"] < 100 or not 0 <= settings["mission"] <= 1e12:
        raise ValueError("Use confidence between 0 and 100% and a target time from zero to 1e12.")
    rows = settings["rows"]
    if (
        not isinstance(rows, list)
        or not 1 <= len(rows) <= 10000
        or any(not isinstance(r, dict) for r in rows)
    ):
        raise ValueError("Provide 1–10,000 observation rows.")
    evidence = settings["engineering_evidence"]
    if (
        not isinstance(evidence, dict)
        or evidence.get("origin") not in ORIGINS
        or any(
            not isinstance(evidence.get(k, ""), str) or len(evidence.get(k, "")) > 2000
            for k in EVIDENCE_FIELDS
        )
    ):
        raise ValueError(
            "Choose a supported evidence origin and keep descriptions within 2,000 characters."
        )
    data = analysis.validate_data(rows_frame(rows))
    quantiles = parse_percentiles(settings["life_percentiles"])
    cached = deepcopy(request.get("cached_result"))
    if cached:
        cached["notices"] = list(cached.get("fit_notices", cached["notices"]))
    result = (
        unpack(cached)
        if cached
        else analysis.fit_models(
            data,
            settings["models"],
            settings["confidence"] / 100,
            **{k: settings[k] for k in FIT_DEFAULTS},
            quantiles=quantiles,
        )
    )
    for name, fit in result.fits.items():
        spec = MODEL_SPECS[name]
        if spec.adjustment:
            fit.quantiles = quantile_table(fit.distribution, quantiles)
        else:
            lower, upper = (
                (np.full(len(quantiles), np.nan), np.full(len(quantiles), np.nan))
                if spec.compound
                else analysis.fitted_time_bounds(fit.distribution, quantiles, result.confidence)
            )
            fit.quantiles = pd.DataFrame(
                {
                    "Quantile": quantiles,
                    "Lower Estimate": lower,
                    "Point Estimate": fit.distribution.quantile(quantiles),
                    "Upper Estimate": upper,
                }
            )
    if settings["selected"] not in result.fits:
        settings["selected"] = next(iter(result.fits))
    selected = settings["selected"]
    if settings["diagnostic_reference"] not in ["Observed data", *result.fits]:
        settings["diagnostic_reference"] = "Observed data"
    fit = result.fits[selected]
    dist = fit.distribution
    packed = deepcopy(pack(result))
    packed["fit_notices"] = list(result.notices)
    packed["survival_at_target"] = float(analysis.distribution_values(dist, settings["mission"]))
    estimates = {"B10": float(dist.quantile(0.1)), "Median": float(dist.quantile(0.5))}
    packed["b10"] = estimates["B10"] if isfinite(estimates["B10"]) else None
    packed["median_life"] = estimates["Median"] if isfinite(estimates["Median"]) else None
    core_settings = {key: settings[key] for key in projects.DEFAULT_SETTINGS}
    fingerprint = projects.fingerprint(projects.frame_rows(data), core_settings)
    view = {key: settings[key] for key in projects.DEFAULT_VIEW if key != "gof_result"}
    descriptor = [
        selected,
        *[settings[k] for k in FIT_KEYS],
        settings["gof_design"],
        settings["gof_replicates"],
        settings["gof_seed"],
        settings["life_percentiles"],
    ]
    token = settings["gof_request"]
    try:
        requested = bool(token) and json.loads(token) == descriptor
    except ValueError:
        raise ValueError("Invalid goodness-of-fit request.") from None
    gof: dict[str, Any] | None = None
    if requested:
        old = cached.get("gof_record") if cached else None
        if old and old.get("request") == token:
            gof = old["payload"]
        else:
            gof = life_gof.run_tests(
                selected,
                data,
                core_settings,
                settings["gof_design"],
                settings["gof_replicates"],
                settings["gof_seed"],
            )
        payload = cast(dict[str, Any], gof)
        packed["gof_record"] = {"request": token, "payload": payload}
        view["gof_result"] = {
            "input_key": fingerprint,
            "model": selected,
            "payload": gof,
            **{k: settings[k] for k in ["gof_design", "gof_replicates", "gof_seed"]},
        }
        packed["gof_tests"] = table(pd.DataFrame(payload["tests"]))
        packed["gof_bins"] = table(pd.DataFrame(payload["bins"]))
    packed["gof_eligibility"] = life_gof.eligibility(
        selected, data, core_settings, settings["gof_design"]
    )
    packed["fit_quality"] = asdict(
        assess_fit(
            result.comparison,
            selected,
            data,
            core_settings,
            view,
            fingerprint,
            {"Target": settings["mission"], **estimates},
        )
    )
    if settings["plot_view"] == "Censor-aware histogram":
        packed["histogram"] = table(
            life_diagnostics.histogram_table(data, settings["histogram_bins"])[0]
        )
    options = {
        key: view[key]
        for key in [
            "plot_view",
            "show_all",
            "show_points",
            "show_fitted_ci",
            "show_km",
            "show_km_ci",
            "diagnostic_reference",
            "show_components",
            "ci_orientation",
            "histogram_bins",
            "contour_span",
        ]
    }
    figure = analysis.survival_chart(
        result, selected, data, settings["mission"], settings["unit"], **options
    )
    settings["gof_result"] = view.get("gof_result")
    return settings, packed, life_diagnostics.NOTES, json.loads(figure.to_json())
