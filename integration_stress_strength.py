"""The full stress–strength design explorer using original probability and chart engines."""

import json
from copy import deepcopy
from typing import Any

import explorer
import stress_strength
from integration_explorer import configuration as distribution_configuration
from snapshots import pack


def configuration() -> dict[str, Any]:
    return {
        **distribution_configuration(),
        "values": {
            **{
                k: deepcopy(v)
                for k, v in stress_strength.SETTINGS.items()
                if not k.endswith("_source")
            },
            "selected": "Design A",
            "plot_view": "Distribution overlap",
            "show_overlap": True,
        },
        "roles": stress_strength.ROLES,
        "plots": ["Distribution overlap", "Failure contribution"],
    }


def evaluate(request):
    config = configuration()
    supplied = deepcopy(request.get("settings", {}))
    if not isinstance(supplied, dict):
        raise ValueError("Stress–strength settings must be a record.")
    # Earlier web snapshots exposed only Normal means/spreads.
    legacy = {
        key: supplied.pop(key)
        for key in list(supplied)
        if key in {"stress_mean", "stress_sd", "strength_mean", "strength_sd"}
    }
    if set(supplied) - set(config["values"]):
        raise ValueError("Unsupported stress–strength settings.")
    settings: dict[str, Any] = {
        **deepcopy(stress_strength.SETTINGS),
        **deepcopy(config["values"]),
        **supplied,
    }
    if not isinstance(settings["unit"], str):
        raise ValueError("Enter a shared unit.")
    for prefix, label in [("s", "stress"), ("t", "strength")]:
        for parameter, suffix in [("mu", "mean"), ("sigma", "sd")]:
            if label + "_" + suffix in legacy:
                settings[prefix + "_parameters"]["Normal"][parameter] = legacy[label + "_" + suffix]
    for key in ["compare_enabled", "show_overlap"]:
        if type(settings[key]) is not bool:
            raise ValueError(f"{key}: choose on or off.")
    if settings["plot_view"] not in config["plots"] or settings["selected"] not in [
        "Design A",
        "Design B",
    ]:
        raise ValueError("Choose a supported design and chart.")
    if not settings["compare_enabled"]:
        settings["selected"] = "Design A"
    for prefix in stress_strength.ROLES:
        name, bank = settings[prefix + "_model"], settings[prefix + "_parameters"]
        if (
            name not in explorer.STANDARD_MODELS
            or not isinstance(bank, dict)
            or set(bank) - set(explorer.STANDARD_MODELS)
        ):
            raise ValueError("Choose a supported standard distribution.")
        merged = deepcopy(config["values"][prefix + "_parameters"])
        for model, parameters in bank.items():
            if not isinstance(parameters, dict) or set(parameters) != set(merged[model]):
                raise ValueError(f"{model}: supply the correct distribution parameters.")
            merged[model] = parameters
        settings[prefix + "_parameters"] = merged
    dependencies = request.get("dependencies", {})
    if not isinstance(dependencies, dict) or set(dependencies) - {
        prefix + "_source" for prefix in stress_strength.ROLES
    }:
        raise ValueError("Unsupported stress–strength source references.")
    sources = {r["id"]: r for r in request.get("sources", [])}
    for key, ref in dependencies.items():
        if not isinstance(ref, dict) or ref.get("run_id") not in sources:
            raise ValueError("Choose a saved model or scenario.")
        source_run = deepcopy(sources[ref["run_id"]])
        if source_run["owner"]["id"] != request["owner"]["id"]:
            raise ValueError("The source must belong to this Part.")
        source_run.setdefault("data_hash", "Unrecorded (legacy web result)")
        choices = stress_strength.saved_sources([source_run])
        source_key = source_run["id"] + " / " + str(ref.get("scenario") or ref.get("model"))
        if source_key not in choices:
            raise ValueError("The saved distribution is unavailable.")
        settings[key] = choices[source_key]
    result = stress_strength.calculate(settings)
    packed = pack(result)
    packed.setdefault("fits", {})
    view = {key: settings[key] for key in ["selected", "plot_view", "show_overlap"]}
    plot = json.loads(stress_strength.chart(result, unit=settings["unit"], **view).to_json())
    return settings, packed, stress_strength.NOTES, plot
