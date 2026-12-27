"""The schema model: types, fields, and questions about them."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any

from pygration.model import Snapshot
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

    def same_types(self, other: "Schema") -> bool:
        """Compare two schemas without regard to the order of types and fields."""

        def unordered(schema: Schema) -> dict[str, Any]:
            return {name: (spec.base, spec.args, spec.kwargs, dict(spec.fields)) for name, spec in schema.types.items()}

        return unordered(self) == unordered(other)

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

        self.require_type(type_name)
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

    def subtypes(self, type_name: str) -> list[TypeSpec]:
        """Return a type and every type that inherits from it."""

        return [spec for name, spec in self.types.items() if self.is_subtype(name, type_name)]

    def field_owner(self, type_name: str, field_name: str) -> TypeSpec | None:
        """Return the nearest type in the base chain that declares a field."""

        return next((spec for spec in self.base_chain(type_name) if field_name in spec.fields), None)

    def require_type(self, name: str) -> TypeSpec:
        """Return a type or raise ``SchemaError``."""

        try:
            return self.types[name]
        except KeyError as error:
            raise SchemaError(f"Type {name!r} does not exist") from error

    def require_field(self, type_name: str, field_name: str) -> FieldSpec:
        """Return a field declared on the type itself or raise ``SchemaError``."""

        try:
            return self.require_type(type_name).fields[field_name]
        except KeyError as error:
            raise SchemaError(f"Field {field_name!r} does not exist on {type_name!r}") from error


class SchemaError(ValueError):
    """Raised when a migration attempts an invalid schema mutation."""
