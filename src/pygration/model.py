"""In-memory graph document primitives used by the migration engine.

The key design choice in this module is that migrations do not operate on a
storage format. They operate on a normalized Python-level graph that can be
produced from any consumer-owned object model by an adapter.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import TypeAlias


# A revision name, or a number: 0 before the first migration, and otherwise the
# count of applied migrations, as stored before revisions had names.
Version: TypeAlias = int | str
ScalarValue: TypeAlias = str | int | float | bool | None


@dataclass(slots=True, frozen=True)
class Reference:
    """A stable edge to another node in the snapshot graph.

    References allow adapters to preserve arbitrary graph shapes, including
    shared sub-objects and cycles, instead of assuming a tree structure.
    """

    target: str


Value: TypeAlias = ScalarValue | Reference | list["Value"] | tuple["Value", ...] | dict[str, "Value"]


@dataclass(slots=True)
class Node:
    """A mutable node description inside a snapshot graph."""

    identifier: str
    type_name: str
    fields: dict[str, Value] = field(default_factory=dict)

    def copy(self) -> "Node":
        """Create a structural copy so migrations can edit safely."""

        return Node(identifier=self.identifier, type_name=self.type_name, fields=clone_value(self.fields))


@dataclass(slots=True)
class Snapshot:
    """A versioned graph of normalized nodes.

    Consumers can store the version however they want. The library simply keeps
    it attached to the snapshot so migration orchestration is straightforward.
    """

    root: str
    nodes: dict[str, Node]
    version: Version = 0

    def copy(self) -> "Snapshot":
        """Deep-copy all nodes and values for isolated migration execution."""

        return Snapshot(
            root=self.root,
            version=self.version,
            nodes={identifier: node.copy() for identifier, node in self.nodes.items()},
        )

    def require_node(self, identifier: str) -> Node:
        """Return a node or raise a precise error when the graph is invalid."""

        try:
            return self.nodes[identifier]
        except KeyError as error:
            message = f"Unknown node identifier: {identifier!r}"
            raise KeyError(message) from error

    def iter_references(self, value: Value) -> Iterator[Reference]:
        """Yield every reference contained in a nested value."""

        yield from iter_references(value)

    def walk(self) -> Iterator[Node]:
        """Traverse the reachable graph starting from the root node.

        Reachability matters because an adapter may keep extra nodes around while
        constructing a snapshot. Migrations should typically focus on the rooted
        object graph that will be reified back into consumer objects.
        """

        seen: set[str] = set()
        pending = [self.root]
        while pending:
            identifier = pending.pop()
            if identifier in seen:
                continue
            seen.add(identifier)
            node = self.require_node(identifier)
            yield node
            for reference in iter_references(node.fields):
                pending.append(reference.target)


def clone_value(value: Value) -> Value:
    """Deep-copy a snapshot value without imposing a storage dependency."""

    if isinstance(value, Reference):
        return Reference(target=value.target)
    if isinstance(value, list):
        return [clone_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(clone_value(item) for item in value)
    if isinstance(value, Mapping):
        return {key: clone_value(item) for key, item in value.items()}
    return value


def iter_references(value: Value) -> Iterator[Reference]:
    """Recursively yield every reference in a nested snapshot value."""

    if isinstance(value, Reference):
        yield value
        return
    if isinstance(value, list | tuple):
        for item in value:
            yield from iter_references(item)
        return
    if isinstance(value, Mapping):
        for item in value.values():
            yield from iter_references(item)
