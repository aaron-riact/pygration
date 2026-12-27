"""Schema primitives and the migration DSL.

The schema model is deliberately small. Migrations mutate a Schema through a
SchemaEditor, and code generation or dynamic type building can replay that
history to obtain the latest runtime types.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any

from pygration.model import Snapshot
from pygration.typeexpr import refers_to, rename_in_annotation
from pygration.validation import ValidationError, find_problems


MISSING = object()


@dataclass(slots=True)
class FieldSpec:
    """A single field definition in a generated type.

    ``args``/``kwargs`` are opaque passthrough: pygration never interprets
    them, it only stores and replays them. A consumer-owned renderer decides
    what they mean (e.g. constraint objects and a label/description to hand
    to some target-specific "make me a field" function) -- see
    ``Schema.effective_fields`` and the renderer pattern in
    ``tests/test_renderer_pattern.py``.
    """

    name: str
    annotation: Any
    default: Any = MISSING
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)

    @property
    def has_default(self) -> bool:
        """Expose whether the field is required without leaking the sentinel."""

        return self.default is not MISSING

    def copy(self) -> "FieldSpec":
        """Copy the field, including its mutable kwargs dict."""

        return replace(self, kwargs=dict(self.kwargs))


@dataclass(slots=True)
class TypeSpec:
    """A generated runtime type with a stable field order.

    ``base`` names the parent type, which may or may not be modeled in this
    schema (see ``SchemaEditor.create_type``).
    ``fields`` holds only the fields declared directly on this type — inherited
    fields are resolved on demand via ``Schema.effective_fields``. ``args``/
    ``kwargs`` are opaque passthrough, same as on ``FieldSpec``.
    """

    name: str
    fields: OrderedDict[str, FieldSpec] = field(default_factory=OrderedDict)
    base: str | None = None
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)

    def copy(self) -> "TypeSpec":
        """Copy the type so schema snapshots stay isolated across replays."""

        return replace(
            self,
            fields=OrderedDict((field_name, spec.copy()) for field_name, spec in self.fields.items()),
            kwargs=dict(self.kwargs),
        )


@dataclass(slots=True)
class Schema:
    """A full generated schema at a specific migration version."""

    types: OrderedDict[str, TypeSpec] = field(default_factory=OrderedDict)

    def copy(self) -> "Schema":
        """Clone the schema so replay operations do not share mutable state."""

        return Schema(types=OrderedDict((type_name, spec.copy()) for type_name, spec in self.types.items()))

    def effective_fields(self, type_name: str) -> "OrderedDict[str, FieldSpec]":
        """Resolve a type's fields by walking its base chain, root ancestor first.

        A subclass's own fields are layered on top of its ancestors', so
        redeclaring a field name overrides the inherited definition in place
        without disturbing its position in the field order. The walk stops
        (without error) at a base name this schema doesn't model -- see
        ``SchemaEditor.create_type``'s docstring on external bases.
        """

        resolved: OrderedDict[str, FieldSpec] = OrderedDict()
        for spec in reversed(self.base_chain(type_name)):
            resolved.update(spec.fields)
        return resolved

    def base_chain(self, type_name: str) -> list[TypeSpec]:
        """Return a type and its modeled ancestors, nearest first."""

        self._require_type(type_name)
        chain: dict[str, TypeSpec] = {}
        current: str | None = type_name
        while current in self.types:
            if current in chain:
                raise SchemaError(f"Cycle detected in base chain for type {type_name!r}")
            chain[current] = self.types[current]
            current = chain[current].base
        return list(chain.values())

    def is_subtype(self, type_name: str, ancestor: str) -> bool:
        """Tell whether a type is the ancestor itself or inherits from it."""

        return any(spec.name == ancestor for spec in self.base_chain(type_name))

    def has_external_base(self, type_name: str) -> bool:
        """Tell whether a type inherits from a type this schema does not model."""

        return self.base_chain(type_name)[-1].base is not None

    def validate(self, snapshot: Snapshot, *, context: str = "") -> None:
        """Raise ``ValidationError`` if the snapshot does not match this schema."""

        problems = find_problems(self, snapshot)
        if problems:
            raise ValidationError(problems, context)

    def _require_type(self, name: str) -> TypeSpec:
        try:
            return self.types[name]
        except KeyError as error:
            raise SchemaError(f"Type {name!r} does not exist") from error


class SchemaError(ValueError):
    """Raised when a migration attempts an invalid schema mutation."""


class SchemaEditor:
    """Small mutation DSL used by migration definitions.

    The editor mirrors the intent of tools such as ActiveRecord migrations:
    describe changes as operations instead of rewriting whole type definitions.
    """

    def __init__(self, schema: Schema):
        self.schema = schema

    def create_type(self, name: str, base: str | None = None, *args: Any, **kwargs: Any) -> TypeSpec:
        """Create a new runtime type and return it for follow-up mutations.

        ``base`` may name a type this schema does not model, e.g. an ancestor
        defined outside pygration. It is stored unvalidated for a renderer to
        resolve. Cycles among modeled types are detected by
        ``Schema.effective_fields``, not here.
        """

        if name in self.schema.types:
            raise SchemaError(f"Type {name!r} already exists")
        spec = TypeSpec(name=name, base=base, args=args, kwargs=kwargs)
        self.schema.types[name] = spec
        return spec

    def delete_type(self, name: str) -> None:
        """Remove a runtime type entirely."""

        self._require_type(name)
        dependents = [candidate.name for candidate in self.schema.types.values() if candidate.base == name]
        if dependents:
            raise SchemaError(f"Cannot delete type {name!r}: {', '.join(dependents)} extend it")
        users = [
            f"{candidate.name}.{field.name}"
            for candidate in self.schema.types.values()
            if candidate.name != name
            for field in candidate.fields.values()
            if refers_to(field.annotation, name)
        ]
        if users:
            raise SchemaError(f"Cannot delete type {name!r}: {', '.join(users)} refer to it")
        del self.schema.types[name]

    def rename_type(self, old_name: str, new_name: str) -> None:
        """Rename a runtime type and every base or annotation that refers to it."""

        if new_name in self.schema.types:
            raise SchemaError(f"Type {new_name!r} already exists")
        spec = self._require_type(old_name)
        spec.name = new_name
        renamed: OrderedDict[str, TypeSpec] = OrderedDict()
        for type_name, candidate in self.schema.types.items():
            if candidate.base == old_name:
                candidate.base = new_name
            for field in candidate.fields.values():
                field.annotation = rename_in_annotation(field.annotation, old_name, new_name)
            renamed[new_name if type_name == old_name else type_name] = candidate
        self.schema.types = renamed

    def add_field(self, type_name: str, field_name: str, annotation: Any, *args: Any, default: Any = MISSING, **kwargs: Any) -> FieldSpec:
        """Add a field to an existing type.

        Trailing ``*args``/``**kwargs`` are stored verbatim on the FieldSpec
        for a renderer to interpret -- see ``FieldSpec``'s docstring.
        """

        spec = self._require_type(type_name)
        if field_name in spec.fields:
            raise SchemaError(f"Field {field_name!r} already exists on {type_name!r}")
        field = FieldSpec(name=field_name, annotation=annotation, default=default, args=args, kwargs=kwargs)
        spec.fields[field_name] = field
        return field

    def remove_field(self, type_name: str, field_name: str) -> None:
        """Remove a field from a generated type."""

        spec = self._require_type(type_name)
        self._require_field(spec, field_name)
        del spec.fields[field_name]

    def rename_field(self, type_name: str, old_name: str, new_name: str) -> None:
        """Rename a field while preserving its order and definition."""

        spec = self._require_type(type_name)
        if new_name in spec.fields:
            raise SchemaError(f"Field {new_name!r} already exists on {type_name!r}")
        field = self._require_field(spec, old_name)
        field.name = new_name
        renamed: OrderedDict[str, FieldSpec] = OrderedDict()
        for field_name, candidate in spec.fields.items():
            renamed[new_name if field_name == old_name else field_name] = candidate
        spec.fields = renamed

    def alter_field(self, type_name: str, field_name: str, *args: Any, annotation: Any = MISSING, default: Any = MISSING, **kwargs: Any) -> FieldSpec:
        """Change an existing field definition in place.

        Passing any ``*args``/``**kwargs`` replaces the field's stored
        passthrough entirely; passing none leaves it untouched.
        """

        spec = self._require_type(type_name)
        field = self._require_field(spec, field_name)
        if annotation is not MISSING:
            field.annotation = annotation
        if default is not MISSING:
            field.default = default
        if args:
            field.args = args
        if kwargs:
            field.kwargs = kwargs
        return field

    def _require_type(self, name: str) -> TypeSpec:
        return self.schema._require_type(name)

    def _require_field(self, spec: TypeSpec, field_name: str) -> FieldSpec:
        try:
            return spec.fields[field_name]
        except KeyError as error:
            raise SchemaError(f"Field {field_name!r} does not exist on {spec.name!r}") from error
