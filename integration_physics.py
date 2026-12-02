"""Complete fatigue and crack-growth controls backed by the original engines."""

import json
from copy import deepcopy
from importlib import import_module
from math import isfinite
from typing import Any

from snapshots import pack

MODULES = {"physics": "fatigue", "physics_strain": "strain_life", "physics_crack": "crack_growth"}
PLOTS = {
    "physics": ["S–N curve", "Damage by block"],
    "physics_strain": ["Strain–life curve", "Cyclic stress–strain"],
    "physics_crack": [
        "Crack size vs cycles",
        "Stress intensity vs crack size",
        "Growth rate vs crack size",
    ],
}


def configuration(kind) -> dict[str, Any]:
    module = import_module(MODULES[kind])
    return {
        "values": {**deepcopy(module.SETTINGS), **deepcopy(module.VIEW)},
        "plots": PLOTS[kind],
        "parameters": getattr(module, "PARAMETERS", {}),
        "models": getattr(module, "MODELS", []),
        "units": ["MPa", "GPa", "Pa", "psi", "ksi"],
    }


def evaluate(request):
    kind = request["tool"]
    module = import_module(MODULES[kind])
    config = configuration(kind)
    supplied = request.get("settings", {})
    if not isinstance(supplied, dict) or set(supplied) - set(config["values"]):
        raise ValueError("Unsupported physics settings.")
    if request.get("dependencies"):
        raise ValueError("This calculation uses the entered material and loading data.")
    settings = {**deepcopy(config["values"]), **deepcopy(supplied)}
    for key, default in config["values"].items():
        value = settings[key]
        if isinstance(default, bool):
            if type(value) is not bool:
                raise ValueError(f"{key}: choose on or off.")
        elif isinstance(default, (int, float)):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not isfinite(value)
            ):
                raise ValueError(f"{key}: enter a finite number.")
        elif isinstance(default, str):
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise ValueError(f"{key}: enter 1–200 characters.")
        elif isinstance(default, list):
            if (
                not isinstance(value, list)
                or len(value) > 10000
                or any(not isinstance(row, dict) for row in value)
            ):
                raise ValueError(f"{key}: provide at most 10,000 data rows.")
    options = {"plot_view": config["plots"], "selected": ["Design A", "Design B"]}
    if kind != "physics_crack":
        options["unit"] = config["units"]
    if kind == "physics":
        for prefix in ["a", "b"]:
            options[prefix + "_source"] = ["Test data", "Specified curve"]
            options[prefix + "_model"] = config["models"]
    elif kind == "physics_strain":
        options.update(
            correction=module.METHODS, input_mode=["Strain amplitude", "Stress amplitude"]
        )
    else:
        options.update(
            endpoint=["Fracture", "Target crack size"],
            a_geometry=["Edge", "Centre"],
            b_geometry=["Edge", "Centre"],
            unit=[module.SETTINGS["unit"]],
        )
    for key, choices in options.items():
        if settings[key] not in choices:
            raise ValueError(f"{key}: choose a supported option.")
    if not settings["compare_enabled"]:
        settings["selected"] = "Design A"
    result = module.calculate(settings)
    view = {key: settings[key] for key in module.VIEW}
    packed = pack(result)
    packed.setdefault("fits", {})
    packed.setdefault("notices", [])
    return settings, packed, module.NOTES, json.loads(module.chart(result, **view).to_json())
