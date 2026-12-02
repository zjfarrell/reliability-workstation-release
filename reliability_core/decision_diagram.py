"""Binary decision diagrams for nonrepairable phased missions.

Each element has one Boolean variable per phase, "working at the end of phase j". Because
nothing is repaired, an element's variables are monotone: working at the end of phase j
implies working at the end of every earlier phase. Variables are ordered element by element,
phases ascending within an element, so every path through the diagram reads an element's
variables together. Probabilities are then exact: on entering an element's variables the
evaluator sums over the phase in which that element fails, follows the consistent branch,
and leaves the element's variables behind (Zang, Sun and Trivedi, 1999).
"""

import sys
from collections.abc import Sequence
from contextlib import contextmanager

import numpy as np

FALSE, TRUE = 0, 1


@contextmanager
def _deep_recursion(limit=200_000):
    previous = sys.getrecursionlimit()
    sys.setrecursionlimit(max(previous, limit))
    try:
        yield
    finally:
        sys.setrecursionlimit(previous)


class Diagram:
    """A shared, reduced, ordered BDD. Node 0 is false and node 1 is true."""

    def __init__(self, phases: int, limit: int = 2_000_000):
        self.phases = phases
        self.limit = limit
        self.var = [sys.maxsize, sys.maxsize]
        self.lo = [FALSE, TRUE]
        self.hi = [FALSE, TRUE]
        self.unique: dict[tuple[int, int, int], int] = {}
        self.memo: dict[tuple[int, int, int], int] = {}

    def __len__(self):
        return len(self.var)

    def node(self, var: int, lo: int, hi: int) -> int:
        if lo == hi:
            return lo
        key = (var, lo, hi)
        found = self.unique.get(key)
        if found is not None:
            return found
        if len(self.var) >= self.limit:
            raise ValueError(
                "The phased mission logic is too large to evaluate exactly. "
                "Reduce the number of phases with different requirements or split the design."
            )
        self.var.append(var)
        self.lo.append(lo)
        self.hi.append(hi)
        self.unique[key] = len(self.var) - 1
        return len(self.var) - 1

    def working(self, element: int, phase: int) -> int:
        """The variable "element is working at the end of phase"."""
        return self.node(element * self.phases + phase, FALSE, TRUE)

    def ite(self, f: int, g: int, h: int) -> int:
        if f == TRUE:
            return g
        if f == FALSE:
            return h
        if g == h:
            return g
        if g == TRUE and h == FALSE:
            return f
        key = (f, g, h)
        found = self.memo.get(key)
        if found is not None:
            return found
        v = min(self.var[f], self.var[g], self.var[h])

        def cofactor(x, high):
            if self.var[x] != v:
                return x
            return self.hi[x] if high else self.lo[x]

        with _deep_recursion():
            hi = self.ite(cofactor(f, True), cofactor(g, True), cofactor(h, True))
            lo = self.ite(cofactor(f, False), cofactor(g, False), cofactor(h, False))
        result = self.node(v, lo, hi)
        self.memo[key] = result
        return result

    def both(self, f: int, g: int) -> int:
        return self.ite(f, g, FALSE)

    def either(self, f: int, g: int) -> int:
        return self.ite(f, TRUE, g)

    def all(self, items: Sequence[int]) -> int:
        result = TRUE
        for item in items:
            result = self.both(result, item)
        return result

    def at_least(self, k: int, items: Sequence[int]) -> int:
        """At least `k` of `items` are true."""
        memo: dict[tuple[int, int], int] = {}

        def visit(i, need):
            if need <= 0:
                return TRUE
            if len(items) - i < need:
                return FALSE
            key = (i, need)
            if key not in memo:
                memo[key] = self.ite(items[i], visit(i + 1, need - 1), visit(i + 1, need))
            return memo[key]

        with _deep_recursion():
            return visit(0, k)

    def probability(self, f: int, survival: Sequence[Sequence[np.ndarray]]) -> np.ndarray:
        """P(f) for independent elements.

        `survival[e]` has one row per phase considered: element e's probability of working at
        the end of each phase, which may be an array (for example over evaluation times).
        Variables for later phases must not occur in `f`.
        """
        phases = self.phases
        shape = np.broadcast(*[np.asarray(s[-1]) for s in survival]).shape if survival else ()
        memo: dict[int, np.ndarray] = {FALSE: np.zeros(shape), TRUE: np.ones(shape)}

        def visit(x):
            found = memo.get(x)
            if found is not None:
                return found
            element = self.var[x] // phases
            rows = survival[element]
            total = np.zeros(shape)
            before = np.ones(shape)
            # The element survives exactly `count` phases, for count = 0 .. len(rows).
            for count in range(len(rows) + 1):
                after = np.asarray(rows[count]) if count < len(rows) else np.zeros(shape)
                weight = before - after
                before = after
                if not np.any(weight):
                    continue
                y = x
                while y > TRUE and self.var[y] // phases == element:
                    y = self.hi[y] if self.var[y] % phases < count else self.lo[y]
                total = total + weight * visit(y)
            memo[x] = total
            return total

        with _deep_recursion():
            return visit(f)
