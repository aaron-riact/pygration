"""Adapters that bridge consumer-owned Python objects and pygration snapshots."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from pygration.model import Node, Reference, Snapshot, Value, Version


class Adapter(Protocol):
    """Protocol for converting consumer objects to and from snapshots."""

    def export(self, root: object, *, version: Version = 0) -> Snapshot:
        """Normalize a consumer-owned object graph into a versioned snapshot."""

    def build(self, snapshot: Snapshot, *, types: Mapping[str, type[Any]] | None = None) -> object:
        """Reify a snapshot back into consumer-owned runtime objects."""


@dataclass(slots=True)
class CallbackAdapter:
    """Generic adapter built from a small set of consumer callbacks.

    This adapter deliberately keeps traversal logic inside the library while the
    consuming application remains responsible for telling pygration what counts
    as a node, how to read fields from a node, and how to build a node again.

    The current implementation supports arbitrary acyclic object graphs and will
    preserve shared references. Cycles require a two-phase construction API and
    are intentionally left out of this first publishable version.
    """

    is_node: Callable[[Any], bool]
    get_type_name: Callable[[Any], str]
    get_fields: Callable[[Any], Mapping[str, Any]]
    construct: Callable[[str, dict[str, Any], Mapping[str, type[Any]] | None], Any]
    identifier_for: Callable[[Any], str] | None = None

    def export(self, root: object, *, version: Version = 0) -> Snapshot:
        """Convert a consumer object graph into a normalized snapshot."""

        nodes: dict[str, Node] = {}
        # Keep each object next to its identifier: an id() is only unique while
        # the object is alive, and get_fields may return temporary objects.
        seen: dict[int, tuple[Any, str]] = {}
        identifiers: set[str] = set()

        def ensure_node(value: Any) -> Reference:
            object_id = id(value)
            if object_id in seen:
                return Reference(seen[object_id][1])

            identifier = self.identifier_for(value) if self.identifier_for else f"n{len(seen) + 1}"
            if identifier in identifiers:
                raise ValueError(f"identifier_for returned {identifier!r} for more than one object")
            identifiers.add(identifier)
            seen[object_id] = (value, identifier)
            fields = {name: export_value(field_value) for name, field_value in self.get_fields(value).items()}
            nodes[identifier] = Node(identifier=identifier, type_name=self.get_type_name(value), fields=fields)
            return Reference(identifier)

        def export_value(value: Any) -> Value:
            if self.is_node(value):
                return ensure_node(value)
            if isinstance(value, list):
                return [export_value(item) for item in value]
            if isinstance(value, tuple):
                return tuple(export_value(item) for item in value)
            if isinstance(value, dict):
                exported: dict[str, Value] = {}
                for key, item in value.items():
                    name = str(key)
                    if name in exported:
                        raise ValueError(f"More than one dict key becomes {name!r} when converted to a string")
                    exported[name] = export_value(item)
                return exported
            return value

        root_reference = ensure_node(root)
        return Snapshot(root=root_reference.target, nodes=nodes, version=version)

    def build(self, snapshot: Snapshot, *, types: Mapping[str, type[Any]] | None = None) -> object:
        """Reify a normalized snapshot into consumer-owned runtime objects."""

        cache: dict[str, Any] = {}
        active: set[str] = set()

        def build_node(identifier: str) -> Any:
            if identifier in cache:
                return cache[identifier]
            if identifier in active:
                raise ValueError(
                    "CallbackAdapter cannot reify cyclic graphs yet. "
                    f"Detected a cycle while building {identifier!r}."
                )

            active.add(identifier)
            node = snapshot.require_node(identifier)
            fields = {name: build_value(value) for name, value in node.fields.items()}
            instance = self.construct(node.type_name, fields, types)
            cache[identifier] = instance
            active.remove(identifier)
            return instance

        def build_value(value: Value) -> Any:
            if isinstance(value, Reference):
                return build_node(value.target)
            if isinstance(value, list):
                return [build_value(item) for item in value]
            if isinstance(value, tuple):
                return tuple(build_value(item) for item in value)
            if isinstance(value, dict):
                return {key: build_value(item) for key, item in value.items()}
            return value

        return build_node(snapshot.root)
