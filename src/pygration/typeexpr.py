"""Annotations as structured data.

A migration may write an annotation as text (``"list[Leaf]"``) or as a runtime
object (``list[int]``). ``parse_annotation`` turns both into the same small
tree, so the schema can find, rename and check the types inside it.
"""

from __future__ import annotations

import ast
import types
import typing
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, TypeAlias


@dataclass(frozen=True, slots=True)
class Name:
    """A type name. ``module`` is set only when the name must be imported."""

    name: str
    module: str | None = None


@dataclass(frozen=True, slots=True)
class Generic:
    """A type with arguments, such as ``dict[str, Leaf]``."""

    origin: Name
    args: tuple["TypeExpr", ...]


@dataclass(frozen=True, slots=True)
class Union:
    """A choice of types, such as ``Leaf | None``."""

    members: tuple["TypeExpr", ...]


@dataclass(frozen=True, slots=True)
class Literal:
    """A choice of exact values, such as ``Literal["left", "right"]``."""

    values: tuple[Any, ...]


@dataclass(frozen=True, slots=True)
class Opaque:
    """Source text that pygration keeps but does not interpret."""

    source: str


TypeExpr: TypeAlias = Name | Generic | Union | Literal | Opaque

NONE = Name("None")
ELLIPSIS = Name("...")

_BUILTIN_ALIASES = {"List": "list", "Dict": "dict", "Tuple": "tuple", "Set": "set", "FrozenSet": "frozenset", "Type": "type"}


def parse_annotation(annotation: Any) -> TypeExpr:
    """Parse annotation text or a runtime annotation into a type expression."""

    if isinstance(annotation, TypeExpr):
        return annotation
    if isinstance(annotation, str):
        try:
            tree = ast.parse(annotation.strip(), mode="eval").body
        except SyntaxError:
            return Opaque(annotation)
        return _parse_node(tree)
    return _parse_runtime(annotation)


def render_expr(expr: TypeExpr) -> str:
    """Render a type expression as Python source."""

    match expr:
        case Name(name, module):
            return f"{module}.{name}" if module else name
        case Generic(origin, args):
            return f"{render_expr(origin)}[{', '.join(map(render_expr, args)) or '()'}]"
        case Union(members):
            return " | ".join(map(render_expr, members))
        case Literal(values):
            return f"Literal[{', '.join(map(repr, values))}]"
        case Opaque(source):
            return source


def names_in(expr: TypeExpr) -> Iterator[Name]:
    """Yield every type name in an expression."""

    match expr:
        case Name():
            yield expr
        case Generic(origin, args):
            yield origin
            for arg in args:
                yield from names_in(arg)
        case Union(members):
            for member in members:
                yield from names_in(member)
        case Opaque(source):
            for node in ast.walk(_parse_source(source)):
                if isinstance(node, ast.Name):
                    yield Name(node.id)


def refers_to(annotation: Any, type_name: str) -> bool:
    """Tell whether an annotation mentions a schema type."""

    return Name(type_name) in names_in(parse_annotation(annotation))


def rename_in_annotation(annotation: Any, old_name: str, new_name: str) -> Any:
    """Replace a schema type name. Text stays text, and unrelated annotations stay unchanged."""

    if not refers_to(annotation, old_name):
        return annotation
    renamed = _rename(parse_annotation(annotation), old_name, new_name)
    return render_expr(renamed) if isinstance(annotation, str) else renamed


def _rename(expr: TypeExpr, old_name: str, new_name: str) -> TypeExpr:
    match expr:
        case Name(name, None) if name == old_name:
            return Name(new_name)
        case Generic(origin, args):
            return Generic(_rename(origin, old_name, new_name), tuple(_rename(arg, old_name, new_name) for arg in args))
        case Union(members):
            return Union(tuple(_rename(member, old_name, new_name) for member in members))
        case Opaque(source):
            tree = _parse_source(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and node.id == old_name:
                    node.id = new_name
            return Opaque(ast.unparse(tree))
    return expr


def _parse_source(source: str) -> ast.AST:
    try:
        return ast.parse(source.strip(), mode="eval").body
    except SyntaxError:
        return ast.Constant(None)


def _parse_node(node: ast.expr) -> TypeExpr:
    match node:
        case ast.Name(id=name):
            return Name(_BUILTIN_ALIASES.get(name, name))
        case ast.Attribute():
            dotted = ast.unparse(node).removeprefix("typing.")
            return Name(_BUILTIN_ALIASES.get(dotted, dotted))
        case ast.Constant(value=None):
            return NONE
        case ast.Constant(value=value) if value is ...:
            return ELLIPSIS
        case ast.Constant(value=str() as forward_reference):
            return parse_annotation(forward_reference)
        case ast.BinOp(op=ast.BitOr(), left=left, right=right):
            return _union([_parse_node(left), _parse_node(right)])
        case ast.Subscript(value=value, slice=index):
            return _parse_subscript(node, _parse_node(value), index)
    return Opaque(ast.unparse(node))


def _parse_subscript(node: ast.expr, origin: TypeExpr, index: ast.expr) -> TypeExpr:
    items = index.elts if isinstance(index, ast.Tuple) else [index]
    if origin == Name("Literal"):
        try:
            return Literal(tuple(ast.literal_eval(item) for item in items))
        except ValueError:
            return Opaque(ast.unparse(node))
    if not isinstance(origin, Name) or origin.name in {"Annotated", "Callable"}:
        return Opaque(ast.unparse(node))
    args = [_parse_node(item) for item in items]
    if origin.name == "Optional":
        return _union([*args, NONE])
    if origin.name == "Union":
        return _union(args)
    return Generic(origin, tuple(args))


def _parse_runtime(annotation: Any) -> TypeExpr:
    if annotation is None or annotation is type(None):
        return NONE
    if annotation is ...:
        return ELLIPSIS
    if annotation is Any:
        return Name("Any")
    if isinstance(annotation, typing.ForwardRef):
        return parse_annotation(annotation.__forward_arg__)

    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is None and isinstance(annotation, type):
        return _class_name(annotation)
    if origin is typing.Literal:
        return Literal(args)
    if origin in (typing.Union, types.UnionType):
        return _union([parse_annotation(arg) for arg in args])
    # Callable parameters are a plain list and Annotated metadata can be any
    # object, so neither fits the tree.
    if isinstance(origin, type) and origin is not Callable and not hasattr(annotation, "__metadata__"):
        return Generic(_class_name(origin), tuple(parse_annotation(arg) for arg in args))
    return Opaque(repr(annotation).replace("typing.", ""))


def _class_name(cls: type[Any]) -> Name:
    module = cls.__module__
    return Name(cls.__qualname__, None if module == "builtins" else module)


def _union(members: list[TypeExpr]) -> TypeExpr:
    flat: list[TypeExpr] = []
    for member in members:
        for item in member.members if isinstance(member, Union) else (member,):
            if item not in flat:
                flat.append(item)
    return flat[0] if len(flat) == 1 else Union(tuple(flat))
