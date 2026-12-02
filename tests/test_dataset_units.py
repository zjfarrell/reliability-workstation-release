from copy import deepcopy

import pandas as pd
import pytest

from data_assets import declare_metadata, metadata
from dataset_units import convert_dataset, time_factor
from projects import new_analysis, new_project


def dataset_doc(kind="life"):
    return new_project(
        "Units",
        pd.DataFrame(
            [
                {"Time": 48, "Status": "Failed", "Stress": 212, "Stress2": 85},
                {"Time": None, "Status": "Censored", "Stress": None, "Stress2": None},
            ]
        ),
        workspace=kind,
    )


def test_conversion_updates_all_consumers_but_preserves_corrections_and_history():
    doc = dataset_doc()
    d, a = doc["datasets"][0], doc["analyses"][0]
    a["settings"].update(normal_sigma=24, lognormal_sigma=0.5, force_beta=2)
    a["view"].update(mission=240, gof_result={"old": "diagnostic"})
    second = new_analysis(d["id"], "Second")
    second.update(last_run_id="immutable-saved-run")
    doc["analyses"].append(second)
    before = deepcopy(doc)
    values = metadata(doc, d)[0] | {"unit": "days"}
    corrected = declare_metadata(doc, d["id"], "Corrected", values)
    assert corrected["datasets"][0]["rows"] == d["rows"]
    assert corrected["analyses"][0]["view"]["mission"] == 240
    out = convert_dataset(doc, d["id"], "Converted", values)
    assert doc == before
    assert out["datasets"][0]["rows"][0]["Time"] == 2
    assert out["datasets"][0]["rows"][1]["Time"] is None
    assert out["analyses"][0]["settings"]["normal_sigma"] == 1
    assert out["analyses"][0]["settings"]["lognormal_sigma"] == 0.5
    assert out["analyses"][0]["settings"]["force_beta"] == 2
    assert out["analyses"][0]["view"]["mission"] == 10
    assert out["analyses"][0]["view"]["gof_result"] is None
    assert out["analyses"][1]["view"]["mission"] == pytest.approx(1000 / 24)
    assert out["analyses"][1]["last_run_id"] == "immutable-saved-run"
    assert out["datasets"][0]["unit_changes"][-1]["from"]["unit"] == "hours"


def test_affine_dual_stress_and_inactive_mode_conversion():
    doc = dataset_doc("alt_dual")
    d, a = doc["datasets"][0], doc["analyses"][0]
    before = metadata(doc, d)[0] | {"stress_unit": "°F"}
    doc = declare_metadata(doc, d["id"], d["name"], before)
    a = doc["analyses"][0]
    a["view"].update(use_stress=32, use_stress2=50)
    mode = deepcopy(a)
    a["alt_modes"] = {"alt": mode}
    after = before | {"stress_unit": "°C", "stress_unit2": "RH fraction"}
    out = convert_dataset(doc, d["id"], d["name"], after)
    assert out["datasets"][0]["rows"][0]["Stress"] == pytest.approx(100)
    assert out["datasets"][0]["rows"][0]["Stress2"] == pytest.approx(0.85)
    for converted in (out["analyses"][0], out["analyses"][0]["alt_modes"]["alt"]):
        assert converted["view"]["use_stress"] == pytest.approx(0)
        assert converted["view"]["use_stress2"] == pytest.approx(0.5)


@pytest.mark.parametrize("value", ["bad", float("inf"), True, 1e308])
def test_invalid_values_abort_conversion_atomically(value):
    doc = dataset_doc()
    d = doc["datasets"][0]
    d["rows"][0]["Time"] = value
    a = doc["analyses"][0]
    a["settings"]["unit"] = "days"
    values = metadata(doc, d)[0] | {"unit": "hours"}
    before = deepcopy(doc)
    with pytest.raises(ValueError):
        convert_dataset(doc, d["id"], d["name"], values)
    assert doc == before


def test_incompatible_units_custom_labels_conflicts_and_no_change_are_rejected():
    assert time_factor("years", "days") == 365.25
    assert time_factor("months", "years") == pytest.approx(1 / 12)
    assert time_factor("cycles", "cycles") == 1
    with pytest.raises(ValueError, match="calendar"):
        time_factor("cycles", "hours")
    doc = dataset_doc("alt")
    d = doc["datasets"][0]
    values = metadata(doc, d)[0]
    for change, message in [
        ({}, "different"),
        ({"stress_type": "Voltage", "stress_unit": "V"}, "meaning"),
    ]:
        with pytest.raises(ValueError, match=message):
            convert_dataset(doc, d["id"], d["name"], values | change)
    custom = values | {
        "stress_type": "Custom",
        "stress_unit": "Other (positive)",
        "stress_custom_unit": "rpm",
    }
    doc = declare_metadata(doc, d["id"], d["name"], custom)
    with pytest.raises(ValueError, match="custom"):
        convert_dataset(doc, d["id"], d["name"], custom | {"stress_custom_unit": "Hz"})
    doc = dataset_doc()
    d = doc["datasets"][0]
    other = new_analysis(d["id"])
    other["settings"]["unit"] = "days"
    doc["analyses"].append(other)
    with pytest.raises(ValueError, match="conflicting"):
        convert_dataset(doc, d["id"], d["name"], {"unit": "days"})


def test_repairable_target_scales():
    doc = dataset_doc("repairable")
    d = doc["datasets"][0]
    doc["analyses"][0]["view"]["target_mtbf"] = 240
    out = convert_dataset(doc, d["id"], d["name"], {"unit": "days"})
    assert out["analyses"][0]["view"]["target_mtbf"] == 10
