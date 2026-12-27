"""Check that a snapshot matches a schema."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from pygration.model import Node, Reference, Snapshot, iter_references
from pygration.typeexpr import ELLIPSIS, Generic, Literal, Name, TypeExpr, Union, parse_annotation, render_expr

if TYPE_CHECKING:
    from pygration.schema import Schema


# int is accepted for float, as in Python's own typing rules.
_SCALARS: dict[str, tuple[type, ...]] = {
    "None": (type(None),),
    "bool": (bool,),
    "int": (int,),
    "float": (float, int),
    "complex": (complex, float, int),
    "str": (str,),
    "bytes": (bytes,),
}
_COLLECTIONS: dict[str, tuple[type, ...]] = {
    "list": (list,),
    "tuple": (tuple,),
    "set": (set,),
    "frozenset": (frozenset,),
    "Sequence": (list, tuple),
    "MutableSequence": (list,),
    "Collection": (list, tuple, set, frozenset, dict),
    "Iterable": (list, tuple, set, frozenset, dict),
}
_MAPPINGS = {"dict", "Mapping", "MutableMapping"}


class ValidationError(ValueError):
    """Raised when a snapshot does not match its schema."""

    def __init__(self, problems: list[str], context: str = ""):
        self.problems = problems
        super().__init__("\n- ".join([context or "Snapshot does not match the schema:", *problems]))


def find_problems(schema: Schema, snapshot: Snapshot) -> list[str]:
    """Describe every mismatch in the nodes that can be reached from the root.

    Types that the schema does not define, such as imported classes, are not
    checked.
    """

    problems: list[str] = []
    seen = {snapshot.root}
    pending = [snapshot.root]
    if snapshot.root not in snapshot.nodes:
        return [f"root node {snapshot.root!r} does not exist"]
    while pending:
        node = snapshot.nodes[pending.pop()]
        problems.extend(_node_problems(schema, snapshot, node))
        for reference in iter_references(node.fields):
            if reference.target not in snapshot.nodes:
                problems.append(f"{_label(node)} refers to missing node {reference.target!r}")
            elif reference.target not in seen:
                seen.add(reference.target)
                pending.append(reference.target)
    return problems


def _label(node: Node) -> str:
    return f"{node.type_name} {node.identifier!r}"


def _node_problems(schema: Schema, snapshot: Snapshot, node: Node) -> Iterator[str]:
    if node.type_name not in schema.types:
        yield f"{_label(node)} has a type that is not in the schema"
        return
    fields = schema.effective_fields(node.type_name)
    for name, spec in fields.items():
        if name not in node.fields:
            if not spec.has_default:
                yield f"{_label(node)} has no value for required field {name!r}"
            continue
        expected = parse_annotation(spec.annotation)
        if not _matches(schema, snapshot, node.fields[name], expected):
            yield f"{_label(node)} field {name!r} should be {render_expr(expected)}, got {node.fields[name]!r}"
    for name in node.fields:
        if name not in fields and not schema.has_external_base(node.type_name):
            yield f"{_label(node)} has unknown field {name!r}"


def _matches(schema: Schema, snapshot: Snapshot, value: Any, expected: TypeExpr) -> bool:
    match expected:
        case Union(members):
            return any(_matches(schema, snapshot, value, member) for member in members)
        case Literal(values):
            return any(type(value) is type(option) and value == option for option in values)
        case Name(name, None) if name in schema.types:
            return isinstance(value, Reference) and _target_is_a(schema, snapshot, value, name)
        case Name(name, None | "collections.abc"):
            return _matches_container(name, value)
        case Generic(Name(name, None | "collections.abc"), args):
            return _matches_container(name, value) and _items_match(schema, snapshot, value, name, args)
    return True


def _target_is_a(schema: Schema, snapshot: Snapshot, reference: Reference, type_name: str) -> bool:
    target = snapshot.nodes.get(reference.target)
    # A missing node or an unknown type is reported on its own.
    if target is None or target.type_name not in schema.types:
        return True
    return schema.is_subtype(target.type_name, type_name) or schema.has_external_base(target.type_name)


def _matches_container(name: str, value: Any) -> bool:
    if name in _MAPPINGS:
        return isinstance(value, dict)
    allowed = _SCALARS.get(name) or _COLLECTIONS.get(name)
    return allowed is None or isinstance(value, allowed)


def _items_match(schema: Schema, snapshot: Snapshot, value: Any, name: str, args: tuple[TypeExpr, ...]) -> bool:
    if name in _MAPPINGS:
        # Adapters turn keys into strings, so only the values can be checked.
        return len(args) != 2 or all(_matches(schema, snapshot, item, args[1]) for item in value.values())
    if name == "tuple" and not (len(args) == 2 and args[1] == ELLIPSIS):
        return len(value) == len(args) and all(
            _matches(schema, snapshot, item, arg) for item, arg in zip(value, args, strict=True)
        )
    if name in _COLLECTIONS:
        return all(_matches(schema, snapshot, item, args[0]) for item in value)
    return True
