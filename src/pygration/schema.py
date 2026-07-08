"""Schema primitives and the migration DSL.

The schema model is deliberately small. Migrations mutate a Schema through a
SchemaEditor, and code generation or dynamic type building can replay that
history to obtain the latest runtime types.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any


MISSING = object()


@dataclass(slots=True)
class FieldSpec:
    """A single field definition in a generated type.

    ``args``/``kwargs`` are opaque passthrough: pygration never interprets
    them, it only stores and replays them. A consumer-owned renderer decides
    what they mean (e.g. constraint objects and a label/description to hand
    to some target-specific "make me a field" function) -- see
    ``Schema.effective_fields`` and the renderer pattern in
    ``examples/``/``tests/test_renderer_pattern.py``.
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


@dataclass(slots=True)
class TypeSpec:
    """A generated runtime type with a stable field order.

    ``base`` names another type in the same schema this type inherits from.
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

        return TypeSpec(
            name=self.name,
            fields=OrderedDict(
                (field_name, FieldSpec(field.name, field.annotation, field.default, field.args, dict(field.kwargs)))
                for field_name, field in self.fields.items()
            ),
            base=self.base,
            args=self.args,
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

        chain: list[TypeSpec] = [self._require_type(type_name)]
        seen: set[str] = {type_name}
        current = chain[0].base
        while current is not None and current in self.types:
            if current in seen:
                raise SchemaError(f"Cycle detected in base chain for type {type_name!r}")
            seen.add(current)
            spec = self.types[current]
            chain.append(spec)
            current = spec.base

        resolved: OrderedDict[str, FieldSpec] = OrderedDict()
        for spec in reversed(chain):
            resolved.update(spec.fields)
        return resolved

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

        ``base`` does not have to be modeled in this schema -- a schema may
        deliberately describe only a slice of a larger type system (e.g. one
        family of classes whose real ancestor is defined elsewhere, outside
        pygration entirely). An unmodeled base is not validated at all: it's
        opaque to pygration, passed straight through for a renderer to
        resolve however its target system does. ``Schema.effective_fields``
        stops walking at the first base name this schema doesn't contain,
        rather than erroring.

        This does trade away eager, create-time cycle rejection for bases
        that *are* modeled (previously guaranteed since a base had to exist
        before its subtype could reference it) -- a cycle among modeled
        types is now only caught lazily, the first time effective_fields
        walks it.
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
        del self.schema.types[name]

    def rename_type(self, old_name: str, new_name: str) -> None:
        """Rename a runtime type while preserving field order, metadata, and any subclasses' base references."""

        if new_name in self.schema.types:
            raise SchemaError(f"Type {new_name!r} already exists")
        spec = self._require_type(old_name)
        spec.name = new_name
        renamed: OrderedDict[str, TypeSpec] = OrderedDict()
        for type_name, candidate in self.schema.types.items():
            if candidate.base == old_name:
                candidate.base = new_name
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
