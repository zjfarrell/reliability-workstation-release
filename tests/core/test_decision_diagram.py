"""The shared decision diagram's reduction rules, size limit and Boolean operations."""

from itertools import product

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from reliability_core.decision_diagram import FALSE, TRUE, Diagram


def test_nodes_are_reduced_and_shared():
    d = Diagram(phases=1)
    assert d.node(0, TRUE, TRUE) == TRUE
    a = d.working(0, 0)
    assert d.working(0, 0) == a
    assert len(d) == 3


def test_either_and_at_least_match_their_probabilities():
    d = Diagram(phases=1)
    a, b, c = (d.working(i, 0) for i in range(3))
    p = [np.array([0.9]), np.array([0.8]), np.array([0.7])]
    survival = [[x] for x in p]
    either = d.either(a, b)
    assert d.probability(either, survival)[0] == pytest.approx(1 - 0.1 * 0.2)
    two = d.at_least(2, [a, b, c])
    exact = 0.9 * 0.8 + 0.9 * 0.7 + 0.8 * 0.7 - 2 * 0.9 * 0.8 * 0.7
    assert d.probability(two, survival)[0] == pytest.approx(exact)
    assert d.at_least(0, [a]) == TRUE and d.at_least(2, [a]) == FALSE


def test_too_large_a_diagram_is_refused():
    d = Diagram(phases=1, limit=4)
    d.working(0, 0)
    d.working(1, 0)
    with pytest.raises(ValueError, match="too large"):
        d.working(2, 0)


# Random formulas over E elements and P phases, checked against brute-force enumeration of every
# consistent history: element e survives exactly c_e phases, so "working at the end of phase j" is j < c_e.
ELEMENTS, PHASES = 3, 2


def formulas():
    leaves = st.tuples(st.just("var"), st.integers(0, ELEMENTS - 1), st.integers(0, PHASES - 1))
    return st.recursive(
        leaves | st.sampled_from([("true",), ("false",)]),
        lambda children: st.one_of(
            st.tuples(st.just("both"), children, children),
            st.tuples(st.just("either"), children, children),
            st.tuples(st.just("all"), st.lists(children, max_size=3)),
            st.tuples(st.just("ite"), children, children, children),
            st.tuples(st.just("at_least"), st.integers(0, 3), st.lists(children, max_size=3)),
        ),
        max_leaves=8,
    )


def build(d, formula):
    kind, *args = formula
    if kind in ("true", "false"):
        return TRUE if kind == "true" else FALSE
    if kind == "var":
        return d.working(*args)
    if kind in ("all", "at_least"):
        items = [build(d, child) for child in args[-1]]
        return d.all(items) if kind == "all" else d.at_least(args[0], items)
    return getattr(d, kind)(*(build(d, child) for child in args))


def truth(formula, counts):
    kind, *args = formula
    if kind in ("true", "false"):
        return kind == "true"
    if kind == "var":
        return args[1] < counts[args[0]]
    if kind == "both":
        return truth(args[0], counts) and truth(args[1], counts)
    if kind == "either":
        return truth(args[0], counts) or truth(args[1], counts)
    if kind == "ite":
        return truth(args[1] if truth(args[0], counts) else args[2], counts)
    values = [truth(child, counts) for child in args[-1]]
    return all(values) if kind == "all" else sum(values) >= args[0]


def evaluate(d, f, counts):
    while f > TRUE:
        element, phase = divmod(d.var[f], d.phases)
        f = d.hi[f] if phase < counts[element] else d.lo[f]
    return f == TRUE


survivals = st.lists(
    st.lists(st.floats(0.05, 0.95), min_size=PHASES, max_size=PHASES).map(
        lambda values: sorted(values, reverse=True)
    ),
    min_size=ELEMENTS,
    max_size=ELEMENTS,
)


@settings(max_examples=300 * (settings().max_examples // 100), deadline=None)
@given(formulas(), survivals)
def test_diagrams_match_brute_force_logic_and_probability(formula, survival):
    d = Diagram(phases=PHASES)
    f = build(d, formula)
    expected = 0.0
    for counts in product(range(PHASES + 1), repeat=ELEMENTS):
        assert evaluate(d, f, counts) == truth(formula, counts), counts
        weight = 1.0
        for element, count in enumerate(counts):
            rows = [1.0, *survival[element], 0.0]
            weight *= rows[count] - rows[count + 1]
        expected += weight * truth(formula, counts)
    rows = [[np.asarray(p) for p in element] for element in survival]
    assert float(d.probability(f, rows)) == pytest.approx(expected, abs=1e-12)
    # Reduced: no node has equal children, and no two nodes share a triple.
    nodes = list(zip(d.var[2:], d.lo[2:], d.hi[2:], strict=True))
    assert all(lo != hi for _, lo, hi in nodes)
    assert len(set(nodes)) == len(nodes)


def test_probability_broadcasts_over_evaluation_times():
    d = Diagram(phases=1)
    f = d.both(d.working(0, 0), d.working(1, 0))
    times = [[np.array([0.9, 0.5])], [np.array([0.8, 0.5])]]
    np.testing.assert_allclose(d.probability(f, times), [0.72, 0.25])
    assert d.probability(TRUE, []) == 1.0
