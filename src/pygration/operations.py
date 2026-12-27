"""Migration operations as values.

Each operation changes the schema and, when a snapshot is given, the data that
the schema describes. The two halves live together so they cannot disagree.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, TypeVar

from pygration.model import Node, Snapshot, clone_value
from pygration.spec import FieldSpec, Schema, SchemaError, TypeSpec
from pygration.typeexpr import refers_to, rename_in_annotation

T = TypeVar("T")


class IrreversibleError(ValueError):
    """Raised when a migration does not say how to restore the data it changed."""


class Operation(ABC):
    """One step of a migration."""

    @abstractmethod
    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        """Change the schema in place, and the snapshot too if there is one."""

    @abstractmethod
    def inverse(self, before: Schema) -> "Operation":
        """Return the operation that undoes this one. ``before`` is the schema it was applied to."""


@dataclass(frozen=True, slots=True)
class CreateType(Operation):
    """Add a type. No data can use it yet."""

    spec: TypeSpec
    index: int | None = None

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        if self.spec.name in schema.types:
            raise SchemaError(f"Type {self.spec.name!r} already exists")
        schema.types = _with_item(schema.types, self.spec.name, self.spec.copy(), self.index)

    def inverse(self, before: Schema) -> Operation:
        return DeleteType(self.spec.name)


@dataclass(frozen=True, slots=True)
class DeleteType(Operation):
    """Remove a type. Nodes of this type must already be detached from the root."""

    type_name: str

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        schema.require_type(self.type_name)
        others = [spec for spec in schema.types.values() if spec.name != self.type_name]
        dependents = [spec.name for spec in others if spec.base == self.type_name]
        if dependents:
            raise SchemaError(f"Cannot delete type {self.type_name!r}: {', '.join(dependents)} extend it")
        users = [
            f"{spec.name}.{field.name}"
            for spec in others
            for field in spec.fields.values()
            if refers_to(field.annotation, self.type_name)
        ]
        if users:
            raise SchemaError(f"Cannot delete type {self.type_name!r}: {', '.join(users)} refer to it")

        if snapshot is not None:
            in_use = [node.identifier for node in snapshot.walk() if node.type_name == self.type_name]
            if in_use:
                raise SchemaError(f"Cannot delete type {self.type_name!r}: nodes {', '.join(in_use)} still use it")
            for node in _nodes_of(snapshot, [schema.types[self.type_name]]):
                del snapshot.nodes[node.identifier]
        del schema.types[self.type_name]

    def inverse(self, before: Schema) -> Operation:
        return CreateType(before.types[self.type_name].copy(), list(before.types).index(self.type_name))


@dataclass(frozen=True, slots=True)
class RenameType(Operation):
    """Rename a type, every base and annotation that refers to it, and its nodes."""

    old_name: str
    new_name: str

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        if self.new_name in schema.types:
            raise SchemaError(f"Type {self.new_name!r} already exists")
        renamed = schema.require_type(self.old_name)
        if snapshot is not None:
            for node in _nodes_of(snapshot, [renamed]):
                node.type_name = self.new_name
        renamed.name = self.new_name
        schema.types = _with_key_renamed(schema.types, self.old_name, self.new_name)
        for spec in schema.types.values():
            if spec.base == self.old_name:
                spec.base = self.new_name
            for field in spec.fields.values():
                field.annotation = rename_in_annotation(field.annotation, self.old_name, self.new_name)

    def inverse(self, before: Schema) -> Operation:
        return RenameType(self.new_name, self.old_name)


@dataclass(frozen=True, slots=True)
class AddField(Operation):
    """Add a field and write its default into existing nodes.

    Nodes get no value when the field has no default. The migration must then
    supply one, for example with ``map_nodes``. ``fill`` computes the value of
    each node instead, to restore a field that was removed.
    """

    type_name: str
    field: FieldSpec
    index: int | None = None
    fill: Callable[[Node], Any] | None = None

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        name = self.field.name
        owner = schema.require_type(self.type_name)
        if name in owner.fields:
            raise SchemaError(f"Field {name!r} already exists on {self.type_name!r}")
        if snapshot is not None:
            # An absent value of an overridden field meant the inherited default.
            previous = schema.effective_fields(self.type_name).get(name, self.field)
        owner.fields = _with_item(owner.fields, name, self.field.copy(), self.index)
        if snapshot is not None:
            users = _types_using(schema, self.type_name, name)
            if self.fill:
                for node in _nodes_of(snapshot, users):
                    node.fields[name] = self.fill(node)
            else:
                _write_default(snapshot, users, previous)

    def inverse(self, before: Schema) -> Operation:
        return RemoveField(self.type_name, self.field.name)


@dataclass(frozen=True, slots=True)
class RemoveField(Operation):
    """Remove a field and its values. An inherited field of the same name keeps the values."""

    type_name: str
    field_name: str
    restore: Callable[[Node], Any] | None = None

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        removed = schema.require_field(self.type_name, self.field_name)
        users = _types_using(schema, self.type_name, self.field_name) if snapshot is not None else []
        del schema.types[self.type_name].fields[self.field_name]
        if snapshot is None:
            return
        if schema.field_owner(self.type_name, self.field_name):
            _write_default(snapshot, users, removed)
            return
        for node in _nodes_of(snapshot, users):
            node.fields.pop(self.field_name, None)

    def inverse(self, before: Schema) -> Operation:
        field = before.require_field(self.type_name, self.field_name).copy()
        index = list(before.types[self.type_name].fields).index(self.field_name)
        if any(self.field_name in ancestor.fields for ancestor in before.base_chain(self.type_name)[1:]):
            return AddField(self.type_name, field, index)  # the inherited field kept the values
        if self.restore is None:
            raise IrreversibleError(
                f"Removing {self.type_name}.{self.field_name} loses its values. Pass restore= to remove_field to reverse it"
            )
        return AddField(self.type_name, field, index, self.restore)


@dataclass(frozen=True, slots=True)
class RenameField(Operation):
    """Rename a field on a type, on every subtype that overrides it, and in the data."""

    type_name: str
    old_name: str
    new_name: str

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        owner = schema.require_type(self.type_name)
        if self.new_name in owner.fields:
            raise SchemaError(f"Field {self.new_name!r} already exists on {self.type_name!r}")
        schema.require_field(self.type_name, self.old_name)
        for ancestor in schema.base_chain(self.type_name)[1:]:
            if self.old_name in ancestor.fields:
                raise SchemaError(
                    f"Cannot rename {self.type_name}.{self.old_name}: it overrides a field of {ancestor.name!r}, "
                    "so rename it there"
                )
        users = schema.subtypes(self.type_name)
        for spec in users:
            clash = schema.field_owner(spec.name, self.new_name)
            if clash:
                raise SchemaError(f"Field {self.new_name!r} already exists on {clash.name!r}")

        for spec in users:
            if self.old_name in spec.fields:
                spec.fields[self.old_name].name = self.new_name
                spec.fields = _with_key_renamed(spec.fields, self.old_name, self.new_name)
        if snapshot is not None:
            for node in _nodes_of(snapshot, users):
                node.fields = dict(_with_key_renamed(node.fields, self.old_name, self.new_name))

    def inverse(self, before: Schema) -> Operation:
        return RenameField(self.type_name, self.new_name, self.old_name)


@dataclass(frozen=True, slots=True)
class AlterField(Operation):
    """Replace a field definition.

    Values stay the same. If the default changes, nodes without a value get the
    old default, because that is what they meant until now.
    """

    type_name: str
    field: FieldSpec

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        name = self.field.name
        previous = schema.require_field(self.type_name, name)
        if snapshot is not None and previous.default != self.field.default:
            _write_default(snapshot, _types_using(schema, self.type_name, name), previous)
        schema.types[self.type_name].fields[name] = self.field.copy()

    def inverse(self, before: Schema) -> Operation:
        return AlterField(self.type_name, before.require_field(self.type_name, self.field.name).copy())


@dataclass(frozen=True, slots=True)
class MapNodes(Operation):
    """Run custom code on every node of a type, including its subtypes."""

    type_name: str
    function: Callable[[Node], Any]
    undo: Callable[[Node], Any] | None = None

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        schema.require_type(self.type_name)
        if snapshot is not None:
            for node in _nodes_of(snapshot, schema.subtypes(self.type_name)):
                self.function(node)

    def inverse(self, before: Schema) -> Operation:
        if self.undo is None:
            raise IrreversibleError(f"The map_nodes step on {self.type_name!r} has no inverse function")
        return MapNodes(self.type_name, self.undo, self.function)


@dataclass(frozen=True, slots=True)
class MapSnapshot(Operation):
    """Run custom code on the whole snapshot, for example to add or join nodes."""

    function: Callable[[Snapshot], Any]
    undo: Callable[[Snapshot], Any] | None = None

    def apply(self, schema: Schema, snapshot: Snapshot | None = None) -> None:
        if snapshot is None:
            return
        result = self.function(snapshot)
        if result is not None and result is not snapshot:
            raise TypeError("A map_snapshot function must change the snapshot it receives, not return another one")

    def inverse(self, before: Schema) -> Operation:
        if self.undo is None:
            raise IrreversibleError("A map_snapshot step has no inverse function")
        return MapSnapshot(self.undo, self.function)


def _types_using(schema: Schema, type_name: str, field_name: str) -> list[TypeSpec]:
    """Return the type and the subtypes that inherit this exact field without overriding it."""

    owner = schema.types[type_name]
    return [spec for spec in schema.subtypes(type_name) if schema.field_owner(spec.name, field_name) is owner]


def _nodes_of(snapshot: Snapshot, specs: Iterable[TypeSpec]) -> list[Node]:
    names = {spec.name for spec in specs}
    return [node for node in snapshot.nodes.values() if node.type_name in names]


def _write_default(snapshot: Snapshot, specs: Iterable[TypeSpec], field: FieldSpec) -> None:
    if field.has_default:
        for node in _nodes_of(snapshot, specs):
            if field.name not in node.fields:
                node.fields[field.name] = clone_value(field.default)


def _with_item(items: OrderedDict[str, T], key: str, item: T, index: int | None) -> OrderedDict[str, T]:
    pairs = list(items.items())
    pairs.insert(len(pairs) if index is None else index, (key, item))
    return OrderedDict(pairs)


def _with_key_renamed(items: dict[str, T], old_key: str, new_key: str) -> OrderedDict[str, T]:
    return OrderedDict((new_key if key == old_key else key, item) for key, item in items.items())
