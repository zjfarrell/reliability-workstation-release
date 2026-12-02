"""Full single/dual stress ALT fitting and exploration using original engines."""

import json
from copy import deepcopy
from math import isfinite
from typing import Any

import numpy as np
import pandas as pd

import alt
import alt_plots
from analysis import distribution_values, fitted_survival_bounds
from estimates import parse_percentiles
from fitting import OPTIMIZERS
from mechanism_models import physical_parameters
from snapshots import pack, table, unpack
from stress_units import OFFSETS, SCALES, STRESS_TYPES


def configuration():
    values = {
        **deepcopy(alt.DUAL_SETTINGS),
        **deepcopy(alt.DUAL_VIEW),
        **deepcopy(alt.ALT_SETTINGS),
        **deepcopy(alt.ALT_VIEW),
        "dual": False,
        "rows": alt.alt_example().to_dict("records"),
    }
    return {
        "values": values,
        "models": alt.ALT_MODELS,
        "dual_models": alt.DUAL_MODELS,
        "plots": alt.ALT_VIEWS,
        "dual_plots": alt.DUAL_VIEWS,
        "dual_defaults": {**deepcopy(alt.DUAL_SETTINGS), **deepcopy(alt.DUAL_VIEW)},
        "dual_example": alt.dual_example().to_dict("records"),
        "optimizers": list(OPTIMIZERS),
        "stress_types": STRESS_TYPES,
        "scales": SCALES,
        "offsets": OFFSETS,
        "fit_keys": ["dual", "rows", *alt.DUAL_SETTINGS],
    }


def evaluate(request):
    config = configuration()
    supplied = deepcopy(request.get("settings", {}))
    if not isinstance(supplied, dict):
        raise ValueError("Unsupported ALT settings.")
    # Reopen early web snapshots which selected a single model.
    if "model" in supplied:
        supplied["models"] = [supplied.pop("model")]
        supplied["selected"] = supplied["models"][0]
    if set(supplied) - set(config["values"]) or request.get("dependencies"):
        raise ValueError("Unsupported ALT settings or dependencies.")
    settings: dict[str, Any] = {**deepcopy(config["values"]), **supplied}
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
        if isinstance(default, str) and (not isinstance(value, str) or len(value) > 2000):
            raise ValueError(f"{key}: enter supported text.")
    dual = settings["dual"]
    models = settings["models"]
    if (
        not isinstance(models, list)
        or not models
        or any(m not in (alt.DUAL_MODELS if dual else alt.ALT_MODELS) for m in models)
    ):
        raise ValueError("Choose at least one model for this stress mode.")
    if settings["optimizer"] not in OPTIMIZERS:
        raise ValueError("Choose a supported optimizer.")
    if settings["plot_view"] not in (alt.DUAL_VIEWS if dual else alt.ALT_VIEWS):
        raise ValueError("Choose a plot for this stress mode.")
    if settings["unit"] not in ["hours", "cycles", "days", "months", "years", "minutes", "seconds"]:
        raise ValueError("Choose a supported time unit.")
    for suffix in ["", "2"] if dual else [""]:
        kind = settings["stress_type" + suffix]
        if kind not in STRESS_TYPES or settings["stress_unit" + suffix] not in STRESS_TYPES[kind]:
            raise ValueError("Choose units compatible with the stress type.")
    rows = settings["rows"]
    if (
        not isinstance(rows, list)
        or not 1 <= len(rows) <= 10000
        or any(not isinstance(r, dict) for r in rows)
    ):
        raise ValueError("Provide 1–10,000 ALT observation rows.")
    unit2 = settings["stress_unit2"] if dual else None
    data = alt.validate_alt_data(pd.DataFrame(rows), settings["stress_unit"], unit2)
    cached = deepcopy(request.get("cached_result"))
    if cached:
        cached["notices"] = list(cached.get("fit_notices", cached["notices"]))
    result = (
        unpack(cached)
        if cached
        else alt.fit_alt(
            data,
            models,
            settings["confidence"] / 100,
            settings["stress_unit"],
            settings["optimizer"],
            unit2,
        )
    )
    selected = settings["selected"]
    if selected not in result.fits:
        selected = result.comparison.Model.iloc[0]
        settings["selected"] = selected
    if not 0 <= settings["mission"] <= 1e12:
        raise ValueError("Target time must be between zero and 1e12.")
    view = {key: settings[key] for key in (alt.DUAL_VIEW if dual else alt.ALT_VIEW)}
    model = result.fits[selected]
    use = alt.use_condition(result, view)
    quantiles = parse_percentiles(view["life_percentiles"])
    distribution = model.distribution(use, result.confidence)
    packed = deepcopy(pack(result))
    packed["fit_notices"] = list(result.notices)
    packed["life_estimates"] = table(alt.prediction_table(model, use, result.confidence, quantiles))
    packed["stress_summary"] = table(
        alt.stress_summary(model, data, result.stress_unit, use, result.confidence, unit2)
    )
    physical_name, physical = physical_parameters(model, result.stress_unit, unit2)
    if physical_name:
        packed["physical_parameters"] = table(physical)
        packed["physical_form"] = physical_name
    packed["survival_at_target"] = float(distribution_values(distribution, view["mission"]))
    packed["median_life"] = float(distribution.quantile(0.5))
    packed["mean_life"] = float(distribution.mean) if np.isfinite(distribution.mean) else None
    if model.covariance is not None and view["mission"] > 0:
        lower, upper = fitted_survival_bounds(
            distribution, np.array([view["mission"], view["mission"]]), result.confidence
        )
        if np.isfinite([lower[0], upper[0]]).all():
            packed["survival_lower"] = float(lower[0])
            packed["survival_upper"] = float(upper[0])
    if alt.outside_test_region(data, view):
        packed["notices"].append(
            "Use condition is outside the tested stress region; this is an extrapolated prediction."
        )
    if model.family == "Normal" and float(distribution.CDF(xvals=0, show_plot=False)) > 0.00005:
        packed["notices"].append(
            f"Normal model assigns {float(distribution.CDF(xvals=0, show_plot=False)):.2%} probability to negative life at this use condition."
        )
    figure = alt_plots.alt_chart(result, selected, data, settings, view)
    if not dual:
        # Downstream mission and duration engines detect dual stress from these
        # fields. Dormant editor values stay in tool_inputs, not model settings.
        for key in list(settings):
            if key.endswith("2"):
                settings.pop(key)
    return (
        settings,
        packed,
        [
            "Constant stress per unit; common distribution shape or spread across tested stresses.",
            "Extrapolation assumes the stress–life relationship continues to use conditions.",
            "Bounds are approximate pointwise intervals and exclude model-choice uncertainty.",
        ],
        json.loads(figure.to_json()),
    )
