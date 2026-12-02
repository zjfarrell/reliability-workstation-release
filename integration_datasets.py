"""Use the original dataset validation and physical conversion rules for web assets."""

from copy import deepcopy
from typing import Any

from data_assets import KINDS, columns, declare_metadata, metadata_from_settings, validation
from dataset_units import convert_dataset
from stress_units import STRESS_TYPES


def configuration():
    return {
        "kinds": KINDS,
        "columns": {k: columns(k) for k in KINDS},
        "defaults": {k: metadata_from_settings(k, {}) for k in KINDS},
        "stress_types": STRESS_TYPES,
    }


def operation(request) -> dict[str, Any]:
    asset = deepcopy(request["asset"])
    if asset["workspace"] not in KINDS:
        raise ValueError("Choose a supported observation type.")
    doc = {"datasets": [asset], "analyses": []}
    values = request.get("metadata", asset.get("metadata", {}))
    if request.get("operation") == "convert_controls":
        inputs = deepcopy(request["inputs"])
        blanks = {
            k
            for k in ("normal_sigma", "mission", "target_mtbf", "use_stress", "use_stress2")
            if inputs.get(k) == ""
        }
        inputs.update({k: None for k in blanks})
        # Load the saved rows verbatim. Only dimensioned analysis controls change.
        asset["metadata"] = metadata_from_settings(asset["workspace"], inputs)
        asset["rows"] = []
        doc["analyses"] = [
            {
                "dataset_id": asset["id"],
                "workspace": asset["workspace"],
                "settings": deepcopy(inputs),
                "view": deepcopy(inputs),
            }
        ]
        if asset["metadata"] == values:
            return {"inputs": request["inputs"]}
        doc = convert_dataset(doc, asset["id"], asset["name"], values)
        mode = doc["analyses"][0]
        keys = ("normal_sigma", "mission", "target_mtbf", "use_stress", "use_stress2")
        return {
            "inputs": {
                **values,
                **{
                    k: (
                        ""
                        if k in blanks
                        else mode["settings" if k == "normal_sigma" else "view"][k]
                    )
                    for k in keys
                    if k in inputs
                },
                **({"gof_request": ""} if "gof_request" in inputs else {}),
            }
        }
    if request.get("operation") == "convert":
        doc = convert_dataset(doc, asset["id"], asset["name"], values)
    else:
        doc = declare_metadata(doc, asset["id"], asset["name"], values)
    asset = doc["datasets"][0]
    return {"asset": asset, "validation": validation(asset, asset["metadata"])}
