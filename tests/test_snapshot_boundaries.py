"""Persisted table corruption fails explicitly without inventing missing measurements."""

import json
from copy import deepcopy

import pandas as pd
import pytest

from planning import PLAN_SETTINGS
from sequential_planning import calculate_sequential
from snapshots import pack, restore_table, table, unpack
from source_tracking import updated_settings


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"columns": "Time", "data": [[1]]},
        {"columns": ["Time"], "data": {"Time": [1]}},
        {"columns": ["Time", "Status"], "data": [[1, "Failed"], [2]]},
        {"columns": ["Time"], "data": [[1, "Failed"]]},
        {"columns": ["Time"], "data": [None]},
    ],
)
def test_invalid_saved_table_is_rejected_without_modifying_payload(payload):
    original = deepcopy(payload)
    with pytest.raises(ValueError, match=r"[Ss]aved table"):
        restore_table(payload)
    assert payload == original


@pytest.mark.parametrize("rows", [[], [[1.0, None], [2.0, 3.0]]])
def test_valid_saved_tables_keep_explicit_missing_values_and_empty_tables(rows):
    original = pd.DataFrame(rows, columns=["Time", "Estimate"])
    restored = restore_table(json.loads(json.dumps(table(original), allow_nan=False)))
    pd.testing.assert_frame_equal(restored, original)


def test_sequential_snapshot_preserves_every_field_and_table_without_recalculation(monkeypatch):
    result = calculate_sequential({**PLAN_SETTINGS, "seq_outcomes": "P " * 24 + "F " * 3})
    payload = json.loads(json.dumps(pack(result), allow_nan=False))
    before = deepcopy(payload)
    monkeypatch.setattr(
        "sequential_planning.calculate_sequential",
        lambda *_args: pytest.fail("A saved decision must not be recalculated."),
    )
    restored = unpack(payload)
    for name, expected in vars(result).items():
        actual = getattr(restored, name)
        if isinstance(expected, pd.DataFrame):
            pd.testing.assert_frame_equal(actual, expected)
        else:
            assert actual == expected
    assert payload == before


@pytest.mark.parametrize("prefix", [None, ""])
def test_source_update_requires_a_selected_distribution(prefix):
    settings = {"unit": "hours", "a_parameters": {"Weibull": {"alpha": 10.0}}}
    candidate = {"unit": "hours", "model": "Weibull", "parameters": {"alpha": 20.0}}
    before = deepcopy(settings)
    with pytest.raises(ValueError, match="which distribution"):
        updated_settings(settings, candidate, "explorer", prefix)
    assert settings == before
