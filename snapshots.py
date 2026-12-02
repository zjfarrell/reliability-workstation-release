"""JSON-only result snapshots. Reopening never runs a fit or unpickles code."""

from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pandas as pd

from adjusted_weibull import AdjustedWeibull
from analysis import Analysis
from compound_models import CompoundWeibull
from models import MODEL_SPECS

PARAMETERS = {name: spec.parameters for name, spec in MODEL_SPECS.items()}


def table(frame: pd.DataFrame):
    import json

    return json.loads(frame.to_json(orient="split", double_precision=15))


def restore_table(value: object) -> pd.DataFrame:
    """Restore complete rows; malformed saved tables must not acquire padded cells."""
    if not isinstance(value, dict):
        raise ValueError("Unsupported saved table format.")
    columns, rows = value.get("columns"), value.get("data")
    if not isinstance(columns, list) or not isinstance(rows, list):
        raise ValueError("Saved tables require column and row lists.")
    if any(not isinstance(row, list) or len(row) != len(columns) for row in rows):
        raise ValueError("Saved table rows must match the recorded columns.")
    return pd.DataFrame(rows, columns=columns)


def pack(result):
    from result_records import provenance

    return {**_pack(result), "build_provenance": provenance(result)}


def _pack(result):
    if getattr(result, "workspace", "life") == "system_allocation":
        from system_allocation import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "system_comparison":
        from system_comparison import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "system":
        from system_reliability import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "mission":
        from mission_workspace import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "physics_mechanism":
        from mechanism_models import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "physics_crack":
        from crack_growth import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "physics_strain":
        from strain_life import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "physics":
        from fatigue import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "stress_strength":
        from stress_strength import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "explorer":
        from explorer import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "maintenance":
        from maintenance import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "repairable":
        from repairable import pack_result

        return pack_result(result)
    if getattr(result, "workspace", "life") == "planning":
        from planning import pack_plan

        return pack_plan(result)
    if getattr(result, "workspace", "life") == "alt":
        from alt import pack_alt

        return pack_alt(result)
    fits = {}
    for name, fit in result.fits.items():
        attrs = {
            key: float(getattr(fit.distribution, key))
            for key in PARAMETERS[name]
            if getattr(fit.distribution, key, None) is not None
        }
        fits[name] = {
            "parameters": attrs,
            "results": table(fit.results),
            "quantiles": table(fit.quantiles),
            "method": getattr(fit, "method", "Maximum Likelihood Estimation (MLE)"),
            "optimizer": getattr(fit, "optimizer", None),
            "data_method": getattr(fit, "data_method", "Individual observations"),
        }
    return {
        "schema": 1,
        "package_version": "0.9.0",
        "confidence": result.confidence,
        "fits": fits,
        "comparison": table(result.comparison),
        "notices": result.notices,
        "empirical": {
            key: np.asarray(getattr(result.empirical, key)).tolist()
            for key in ["xvals", "SF", "SF_lower", "SF_upper"]
        },
    }


def unpack(payload):
    result = _unpack(payload)
    result.build_provenance = deepcopy(payload.get("build_provenance", {"status": "Unspecified"}))
    return result


def _unpack(payload):
    if payload.get("schema") != 1:
        raise ValueError("Unsupported saved result format.")
    if payload.get("workspace") == "system_allocation":
        from system_allocation import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "system_comparison":
        from system_comparison import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "system":
        from system_reliability import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "mission":
        from mission_workspace import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "physics_mechanism":
        from mechanism_models import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "physics_crack":
        from crack_growth import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "physics_strain":
        from strain_life import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "physics":
        from fatigue import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "stress_strength":
        from stress_strength import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "explorer":
        from explorer import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "maintenance":
        from maintenance import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "repairable":
        from repairable import unpack_result

        return unpack_result(payload)
    if payload.get("workspace") == "planning":
        from planning import unpack_plan

        return unpack_plan(payload)
    if payload.get("workspace") == "alt":
        from alt import unpack_alt

        return unpack_alt(payload)
    fits = {}
    for name, value in payload["fits"].items():
        if name not in PARAMETERS:
            raise ValueError("Unsupported saved model.")
        params = value["parameters"].copy()
        # Gamma derives mu=log(alpha); it accepts uncertainty in both forms.
        spec = MODEL_SPECS[name]
        if spec.family == "Gamma":
            params.pop("mu", None)
        options = {"CI": payload["confidence"]} if spec.curve_ci else {}
        if spec.adjustment:
            dist = AdjustedWeibull(**params)
        else:
            dist = (
                CompoundWeibull(kind=spec.compound, **params)
                if spec.compound
                else spec.distribution(**params, **options)
            )
        fits[name] = SimpleNamespace(
            distribution=dist,
            results=restore_table(value["results"]),
            method=value.get("method", "Maximum Likelihood Estimation (MLE)"),
            optimizer=value.get("optimizer"),
            quantiles=restore_table(value["quantiles"]),
            data_method=value.get("data_method", "Individual observations"),
            **value["parameters"],
        )
    return Analysis(
        fits,
        restore_table(payload["comparison"]),
        SimpleNamespace(
            **{key: np.asarray(values) for key, values in payload["empirical"].items()}
        ),
        payload["notices"],
        payload["confidence"],
    )
