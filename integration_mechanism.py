"""Physical acceleration models, canonical observation banks and trusted fits."""

import json
from copy import deepcopy
from math import isfinite
from typing import Any

import pandas as pd

import eyring_models as eyring
import mechanism_fitting as static
import mechanism_models as models
import thermal_fitting as thermal
from snapshots import pack, table
from stress_units import OFFSETS, SCALES, STRESS_TYPES

FIT_KEYS = [
    "mechanism",
    "compare_enabled",
    "mechanism_fits",
    "thermal_fits",
    "mechanism_fit_confidence",
    "thermal_fit_confidence",
    "eyring_form",
    "eyring_stress_type",
    "eyring_interaction",
]
FIT_KEYS += [
    key
    for key in models.SETTINGS
    if key.endswith("_basis") or (key.startswith("eyring_") and key.endswith("_unit"))
]


def configuration() -> dict[str, Any]:
    return {
        "values": {**deepcopy(models.SETTINGS), **deepcopy(models.VIEW), "mission_enabled": False},
        "models": models.MODELS,
        "thermal_models": models.THERMAL_MODELS,
        "eyring_forms": eyring.FORMS,
        "eyring_stresses": {kind: values[0] for kind, values in eyring.STRESSES.items()},
        "stress_units": STRESS_TYPES,
        "scales": SCALES,
        "offsets": OFFSETS,
        "fit_keys": FIT_KEYS,
    }


def settings_for(supplied) -> dict[str, Any]:
    defaults = configuration()["values"]
    if not isinstance(supplied, dict) or set(supplied) - set(defaults):
        raise ValueError("Unsupported acceleration-model settings.")
    s = {**defaults, **deepcopy(supplied)}
    for key, default in defaults.items():
        value = s[key]
        if isinstance(default, bool) and type(value) is not bool:
            raise ValueError(f"{key}: choose on or off.")
        if isinstance(default, (int, float)) and not isinstance(default, bool):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not isfinite(value)
            ):
                raise ValueError(f"{key}: enter a finite number.")
        if isinstance(default, str) and (not isinstance(value, str) or len(value) > 200):
            raise ValueError(f"{key}: enter at most 200 characters.")
    if s["mechanism"] not in models.MODELS or s["unit"] not in static.HOURS:
        raise ValueError("Choose a supported mechanism and exposure unit.")
    if s["selected"] not in ["Design A", "Design B"]:
        raise ValueError("Choose a displayed design.")
    if not s["compare_enabled"]:
        s["selected"] = "Design A"
    s["mission_enabled"] = False
    for key in ["mechanism_fits", "thermal_fits"]:
        banks = s[key]
        if not isinstance(banks, dict) or len(banks) > 100:
            raise ValueError("Provide supported model data banks.")
        for bank in banks.values():
            if not isinstance(bank, dict) or bank.get("source") not in [
                "Specified coefficients",
                "Fit from data",
            ]:
                raise ValueError("Choose a coefficient source.")
            rows = bank.get("rows", [])
            if (
                not isinstance(rows, list)
                or len(rows) > 10000
                or any(not isinstance(row, dict) for row in rows)
            ):
                raise ValueError("Provide at most 10,000 observations per design.")
            bank.pop("fit", None)  # Never accept coefficients or covariance supplied by a client.
    return s


def context(request) -> dict[str, Any]:
    s = settings_for(request.get("settings", {}))
    prefix = "b" if s["selected"] == "Design B" else "a"
    if s["mechanism"] in models.THERMAL_MODELS:
        return {
            "bank_key": thermal.key(s, prefix),
            "bank_field": "thermal_fits",
            "columns": thermal.COLUMNS,
            "example": thermal.example(s["mechanism"], prefix),
            "thermal": True,
        }
    c, spec = static.context(s, prefix)
    return {
        "bank_key": static.key(s, prefix),
        "bank_field": "mechanism_fits",
        "columns": static.columns(spec),
        "example": static.example(spec, prefix),
        "thermal": False,
        "stress_unit": c["stress_unit"],
        "canonical": c["canonical"],
    }


def evaluate(request):
    if request.get("dependencies"):
        raise ValueError("Acceleration models use their entered observations and coefficients.")
    s = settings_for(request.get("settings", {}))
    is_thermal = s["mechanism"] in models.THERMAL_MODELS
    fitter = thermal if is_thermal else static
    bank_field = "thermal_fits" if is_thermal else "mechanism_fits"
    confidence = s["thermal_fit_confidence" if is_thermal else "mechanism_fit_confidence"]
    cached = request.get("cached_result", {}).get("designs", [])
    for prefix in ["a", "b"] if s["compare_enabled"] else ["a"]:
        bank = fitter.bank(s, prefix)
        if bank["source"] == "Fit from data":
            spec = s["mechanism"] if is_thermal else static.context(s, prefix)[1]
            signature = fitter.signature(bank["rows"], spec, confidence)
            fit = next(
                (d["fit"] for d in cached if (d.get("fit") or {}).get("signature") == signature),
                None,
            )
            bank["fit"] = deepcopy(fit) if fit else fitter.fit(bank["rows"], spec, confidence)
            s[bank_field][fitter.key(s, prefix)] = bank
    result = models.calculate(s)
    packed = pack(result)
    packed["fits"] = {}
    for design in result.designs:
        if design.get("fit"):
            name = design["label"]
            packed[name + " coefficients"] = table(pd.DataFrame(design["fit"]["parameters"]))
            packed[name + " predictions"] = table(pd.DataFrame(design["predictions"]))
            packed[name + " observations"] = table(
                thermal.frame(design["fit"]["rows"], result.temp_unit)
                if is_thermal
                else static.observation_frame(result, design)
            )
    view = {key: s[key] for key in models.VIEW}
    return (
        s,
        packed,
        models.result_notes(result),
        json.loads(models.chart(result, **view).to_json()),
    )
