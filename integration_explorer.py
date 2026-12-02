"""Distribution Explorer web contract, using the same settings and engines as Streamlit."""

import json
from copy import deepcopy
from math import isfinite
from typing import Any

import explorer
from snapshots import pack

UNITS = ["hours", "minutes", "seconds", "cycles", "days", "months", "years", "fraction"]


def configuration():
    values = {k: deepcopy(v) for k, v in explorer.SETTINGS.items() if not k.endswith("_source")}
    return {
        "values": values,
        "models": list(explorer.STANDARD_MODELS),
        "parameters": deepcopy(explorer.DEFAULT_PARAMETERS),
        "families": {name: explorer.MODEL_SPECS[name].family for name in explorer.STANDARD_MODELS},
        "parameter_labels": explorer.PARAMETER_LABELS,
        "plots": explorer.PLOTS,
        "units": UNITS,
    }


def settings_from_request(request) -> dict[str, Any]:
    supplied = deepcopy(request.get("settings", {}))
    if not isinstance(supplied, dict):
        raise ValueError("Explorer settings must be a record.")
    # Keep the earlier simplified saved results usable without rewriting history.
    scale, shape = supplied.pop("scale", None), supplied.pop("shape", None)
    allowed = set(configuration()["values"])
    if set(supplied) - allowed:
        raise ValueError("Unsupported Distribution Explorer settings.")
    settings = deepcopy(explorer.SETTINGS)
    settings.update(supplied)
    if scale is not None:
        settings["e_parameters"]["Weibull"]["alpha"] = scale
    if shape is not None:
        settings["e_parameters"]["Weibull"]["beta"] = shape
    if settings["unit"] not in UNITS:
        raise ValueError("Choose a supported Explorer unit.")
    for key in ["compare_enabled", "censor_enabled"]:
        if type(settings[key]) is not bool:
            raise ValueError(f"{key}: choose on or off.")
    for key in ["target", "age", "censor_time"]:
        value = settings[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
            raise ValueError(f"{key}: enter a finite number.")
    for prefix in ["e", "c"]:
        name = settings[prefix + "_model"]
        bank = settings[prefix + "_parameters"]
        if name not in explorer.STANDARD_MODELS or not isinstance(bank, dict):
            raise ValueError("Choose a supported standard distribution.")
        if set(bank) - set(explorer.STANDARD_MODELS):
            raise ValueError("Unsupported parameter bank.")
        merged = deepcopy(explorer.DEFAULT_PARAMETERS)
        for model, parameters in bank.items():
            if not isinstance(parameters, dict) or set(parameters) != set(merged[model]):
                raise ValueError(f"{model}: supply the correct distribution parameters.")
            merged[model] = parameters
        settings[prefix + "_parameters"] = merged
        if prefix == "e" or settings["compare_enabled"]:
            explorer.distribution(name, merged[name])
    dependencies = request.get("dependencies", {})
    if not isinstance(dependencies, dict) or set(dependencies) - {"e_source", "c_source"}:
        raise ValueError("Unsupported Explorer source references.")
    sources = {run["id"]: run for run in request.get("sources", [])}
    for key, reference in dependencies.items():
        if not isinstance(reference, dict):
            raise ValueError("Choose a saved model reference.")
        run = sources.get(reference.get("run_id"))
        if not run or run["owner"]["id"] != request["owner"]["id"]:
            raise ValueError("The saved fit must belong to this Part.")
        model = reference.get("model")
        if model not in run["result"].get("fits", {}):
            raise ValueError("The saved model is unavailable.")
        settings[key] = explorer.source_from_run(run, model)
    return settings


def evaluate(request):
    settings = settings_from_request(request)
    result = explorer.calculate(settings)
    packed = pack(result)
    packed.setdefault("fits", {})
    views = {
        name: json.loads(explorer.chart(result, unit=settings["unit"], plot_view=name).to_json())
        for name in explorer.PLOTS
    }
    plot = {**views["Survival"], "views": views}
    return settings, packed, explorer.NOTES, plot
