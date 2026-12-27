"""The migration DSL.

Migrations mutate a Schema through an editor, and code generation or dynamic
type building can replay that history to obtain the latest runtime types.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from pygration.model import Node, Snapshot
from pygration.operations import (
    AddField,
    AlterField,
    CreateType,
    DeleteType,
    MapNodes,
    MapSnapshot,
    Operation,
    RemoveField,
    RenameField,
    RenameType,
)
from pygration.spec import MISSING, FieldSpec, Schema, SchemaError, TypeSpec

__all__ = ["MISSING", "UNCHANGED", "FieldSpec", "MigrationEditor", "Schema", "SchemaEditor", "SchemaError", "TypeSpec"]

UNCHANGED: Any = object()


class SchemaEditor:
    """Small mutation DSL used by migration definitions.

    The editor mirrors the intent of tools such as ActiveRecord migrations:
    describe changes as operations instead of rewriting whole type definitions.
    Every operation is applied at once and kept in ``operations``.
    """

    def __init__(self, schema: Schema):
        self.schema = schema
        self.operations: list[Operation] = []

    def create_type(self, name: str, base: str | None = None, *args: Any, **kwargs: Any) -> TypeSpec:
        """Create a new runtime type and return it.

        ``base`` may name a type this schema does not model, e.g. an ancestor
        defined outside pygration. It is stored unvalidated for a renderer to
        resolve. Cycles among modeled types are detected by
        ``Schema.base_chain``, not here.
        """

        self._run(CreateType(TypeSpec(name=name, base=base, args=args, kwargs=kwargs)))
        return self.schema.types[name]

    def delete_type(self, name: str) -> None:
        """Remove a runtime type that no other type extends or refers to."""

        self._run(DeleteType(name))

    def rename_type(self, old_name: str, new_name: str) -> None:
        """Rename a runtime type and every base or annotation that refers to it."""

        self._run(RenameType(old_name, new_name))

    def add_field(self, type_name: str, field_name: str, annotation: Any, *args: Any, default: Any = MISSING, **kwargs: Any) -> FieldSpec:
        """Add a field to an existing type.

        Trailing ``*args``/``**kwargs`` are stored verbatim on the FieldSpec
        for a renderer to interpret -- see ``FieldSpec``'s docstring.
        """

        self._run(AddField(type_name, FieldSpec(field_name, annotation, default, args, kwargs)))
        return self.schema.types[type_name].fields[field_name]

    def remove_field(self, type_name: str, field_name: str, *, restore: Callable[[Node], Any] | None = None) -> None:
        """Remove a field from a generated type.

        ``restore`` computes the value for a node when the migration is
        reversed. Without it, the removal cannot be reversed.
        """

        self._run(RemoveField(type_name, field_name, restore))

    def rename_field(self, type_name: str, old_name: str, new_name: str) -> None:
        """Rename a field, and its overrides in subtypes, while preserving order and definition."""

        self._run(RenameField(type_name, old_name, new_name))

    def alter_field(self, type_name: str, field_name: str, *args: Any, annotation: Any = UNCHANGED, default: Any = UNCHANGED, **kwargs: Any) -> FieldSpec:
        """Change an existing field definition.

        Pass ``default=MISSING`` to remove the default. Passing any
        ``*args``/``**kwargs`` replaces the field's stored passthrough
        entirely; passing none leaves it untouched.
        """

        field = self.schema.require_field(type_name, field_name)
        altered = replace(
            field,
            annotation=field.annotation if annotation is UNCHANGED else annotation,
            default=field.default if default is UNCHANGED else default,
            args=args or field.args,
            kwargs=kwargs or field.kwargs,
        )
        self._run(AlterField(type_name, altered))
        return self.schema.types[type_name].fields[field_name]

    def _run(self, operation: Operation) -> None:
        operation.apply(self.schema)
        self.operations.append(operation)


class MigrationEditor(SchemaEditor):
    """An editor whose operations change the schema and the data together.

    The same migration also runs without data, to replay the schema. Custom
    code therefore belongs in ``map_nodes`` or ``map_snapshot``, which run it
    only when there is data. Give it an ``inverse`` to make the migration
    reversible.
    """

    def __init__(self, schema: Schema, snapshot: Snapshot | None = None):
        super().__init__(schema)
        self._snapshot = snapshot

    def map_nodes(self, type_name: str, function: Callable[[Node], Any], *, inverse: Callable[[Node], Any] | None = None) -> None:
        """Call ``function`` with every node of a type and its subtypes, to change it in place."""

        self._run(MapNodes(type_name, function, inverse))

    def map_snapshot(self, function: Callable[[Snapshot], Any], *, inverse: Callable[[Snapshot], Any] | None = None) -> None:
        """Call ``function`` with the whole snapshot, to change it in place."""

        self._run(MapSnapshot(function, inverse))

    def _run(self, operation: Operation) -> None:
        operation.apply(self.schema, self._snapshot)
        self.operations.append(operation)
