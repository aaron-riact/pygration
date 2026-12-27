"""Ordering for items that depend on each other."""

from __future__ import annotations

from collections.abc import Callable, Iterable


class CycleError(ValueError):
    """Raised when items depend on each other in a circle."""


def parents_first(names: Iterable[str], parents_of: Callable[[str], Iterable[str]]) -> list[str]:
    """Sort names so that parents come first, changing the given order as little as possible."""

    ordered: list[str] = []
    done: set[str] = set()
    for start in names:
        active: set[str] = set()
        stack = [start]
        while stack:
            name = stack[-1]
            if name in done:
                stack.pop()
                continue
            active.add(name)
            waiting = [parent for parent in parents_of(name) if parent not in done]
            for parent in waiting:
                if parent in active:
                    raise CycleError(f"{name!r} and {parent!r} depend on each other")
            if waiting:
                stack.append(waiting[0])
                continue
            stack.pop()
            active.remove(name)
            done.add(name)
            ordered.append(name)
    return ordered
