"""The adoption gate must reject additional instances of existing type errors."""

from quality.typecheck import counts


def test_type_debt_is_counted_not_just_matched_by_description():
    error = {
        "path": "module.py",
        "name": "bad-argument-type",
        "concise_description": "Expected str",
    }
    baseline = counts([error])
    assert sum((counts([error, error]) - baseline).values()) == 1
    assert counts([error]) - baseline == {}
    assert sum((baseline - counts([])).values()) == 1
