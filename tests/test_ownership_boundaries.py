"""Ownership changes validate every selected analysis before mutating the project."""

from copy import deepcopy

import pytest

from parts import assign_analyses, create_part, pin_model
from projects import change_alt_mode, change_physics_mode, change_repairable_mode


@pytest.mark.parametrize(
    "conflict", [{"part_id": "other"}, {"system_id": "system"}, {"workspace": "system"}]
)
def test_failed_assignment_is_atomic(conflict):
    document = {"analyses": [{"id": "first"}, {"id": "second", **conflict}]}
    before = deepcopy(document)
    with pytest.raises(ValueError):
        assign_analyses(document, {"id": "part"}, ["first", "second"])
    assert document == before


def test_reassignment_and_pinned_model_preserve_unrelated_records():
    document = {
        "analyses": [
            {"id": "first", "part_id": "part"},
            {"id": "second"},
            {"id": "third", "part_id": "other"},
        ]
    }
    assign_analyses(document, {"id": "part"}, ["second"])
    assert document["analyses"] == [
        {"id": "first"},
        {"id": "second", "part_id": "part"},
        {"id": "third", "part_id": "other"},
    ]
    before = deepcopy(document)
    with pytest.raises(ValueError, match="part name"):
        create_part(document, " ")
    assert document == before
    part = create_part(document, " Controller ", " P1 ", " A ")
    assert (part["name"], part["number"], part["revision"]) == ("Controller", "P1", "A")
    source = {"parameters": {"rate": 0.1}}
    pin_model(part, source)
    source["parameters"]["rate"] = 0.2
    assert isinstance(part["model"], dict)
    assert part["model"]["parameters"]["rate"] == 0.1


@pytest.mark.parametrize(
    "change,kind",
    [
        (change_alt_mode, "alt"),
        (change_physics_mode, "physics"),
        (change_repairable_mode, "repairable"),
    ],
)
def test_invalid_mode_transition_does_not_change_saved_drafts(change, kind):
    document = {"datasets": []}
    analysis = {"workspace": kind, "settings": {"keep": 123}}
    before = deepcopy(analysis)
    change(document, analysis, kind)
    assert analysis == before
    with pytest.raises(ValueError):
        change(document, analysis, "life")
    assert analysis == before
    assert document == {"datasets": []}
