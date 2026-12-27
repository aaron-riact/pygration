from __future__ import annotations

import collections.abc
import typing
from decimal import Decimal

import pytest

from pygration.codegen import build_types, render_module
from pygration.schema import Schema, SchemaEditor, SchemaError
from pygration.typeexpr import (
    ELLIPSIS, NONE, Generic, Literal, Name, Opaque, Union, parse_annotation, rename_in_annotation, render_expr,
)


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        ("Leaf", Name("Leaf")),
        ("list[Branch | Leaf]", Generic(Name("list"), (Union((Name("Branch"), Name("Leaf"))),))),
        ("Optional['Leaf']", Union((Name("Leaf"), NONE))),
        ("typing.List[int]", Generic(Name("list"), (Name("int"),))),
        ("tuple[int, ...]", Generic(Name("tuple"), (Name("int"), ELLIPSIS))),
        ("Literal['a', -1]", Literal(("a", -1))),
        ("Literal[Color.RED]", Opaque("Literal[Color.RED]")),
        ("not valid(", Opaque("not valid(")),
        (int, Name("int")),
        (None, NONE),
        (typing.Any, Name("Any")),
        (list[int], Generic(Name("list"), (Name("int"),))),
        (dict[str, int] | None, Union((Generic(Name("dict"), (Name("str"), Name("int"))), NONE))),
        (typing.Optional[int], Union((Name("int"), NONE))),
        (typing.Literal["a"], Literal(("a",))),
        (Decimal, Name("Decimal", "decimal")),
        (typing.Sequence[int], Generic(Name("Sequence", "collections.abc"), (Name("int"),))),
        (typing.Callable[[int], str], Opaque("Callable[[int], str]")),
        (collections.abc.Callable[[int], str], Opaque("collections.abc.Callable[[int], str]")),
    ],
)
def test_parse_annotation(annotation, expected):
    assert parse_annotation(annotation) == expected


def test_rendered_annotation_parses_to_the_same_expression():
    for source in ["Leaf", "list[Branch | Leaf]", "Literal['a', -1]", "tuple[int, ...]", "Leaf | None", "tuple[()]"]:
        expr = parse_annotation(source)
        assert parse_annotation(render_expr(expr)) == expr


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        ("dict[str, list[Leaf]]", "dict[str, list[Twig]]"),
        ("Callable[[Leaf], LeafSet]", "Callable[[Twig], LeafSet]"),
        ("Literal['Leaf']", "Literal['Leaf']"),
        ("Optional[int]", "Optional[int]"),
        (list["Leaf"], Generic(Name("list"), (Name("Twig"),))),
    ],
)
def test_rename_in_annotation(annotation, expected):
    assert rename_in_annotation(annotation, "Leaf", "Twig") == expected


def tree_schema() -> tuple[Schema, SchemaEditor]:
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Leaf")
    editor.create_type("Branch")
    editor.add_field("Branch", "children", "list[Branch | Leaf]")
    return schema, editor


def test_rename_type_updates_annotations():
    schema, editor = tree_schema()
    editor.rename_type("Leaf", "Twig")
    editor.rename_type("Branch", "Limb")

    assert schema.types["Limb"].fields["children"].annotation == "list[Limb | Twig]"


def test_delete_type_rejects_types_used_in_annotations():
    schema, editor = tree_schema()

    with pytest.raises(SchemaError, match="Branch.children refer to it"):
        editor.delete_type("Leaf")

    editor.delete_type("Branch")  # a reference to itself does not block deletion
    assert list(schema.types) == ["Leaf"]


def test_dataclass_bases_are_rendered_first():
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("DrawerJoint", base="Joint")
    editor.create_type("Other")
    editor.create_type("Joint")

    types = build_types(schema)

    assert issubclass(types["DrawerJoint"], types["Joint"])


def test_dataclass_base_cycle_is_reported():
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("A", base="B")
    editor.create_type("B", base="A")

    with pytest.raises(SchemaError, match="Cycle detected"):
        render_module(schema)


@pytest.mark.parametrize("style", ["dataclass", "namedtuple"])
def test_runtime_annotations_keep_arguments_and_imports(style):
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Order")
    editor.add_field("Order", "prices", list[Decimal])

    order = build_types(schema, style=style)["Order"]

    assert typing.get_type_hints(order) == {"prices": list[Decimal]}


def test_local_classes_cannot_be_rendered():
    class Local:
        pass

    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Holder")
    editor.add_field("Holder", "value", Local)

    with pytest.raises(SchemaError, match="defined inside a function"):
        render_module(schema)
