from __future__ import annotations

import copy
import math
import pickle
from decimal import Decimal
from pathlib import Path

import pytest
from codegen_samples import Color, Joint

from pygration.codegen import build_types, render_module
from pygration.schema import MISSING, Schema, SchemaEditor, SchemaError

both_styles = pytest.mark.parametrize("style", ["dataclass", "namedtuple"])


def build(style: str, *fields: tuple, name: str = "Item") -> type:
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type(name)
    for field_name, default in fields:
        editor.add_field(name, field_name, "Any", default=default)
    return build_types(schema, style=style)[name]


@both_styles
@pytest.mark.parametrize("default", [1, math.inf, Color.RED, Path("a"), Decimal("1"), [Color.RED]], ids=repr)
def test_defaults_are_recreated(style, default):
    assert build(style, ("value", default))().value == default


@both_styles
@pytest.mark.parametrize("default", [object(), lambda: 1, [object()]])
def test_defaults_without_source_are_reported(style, default):
    with pytest.raises(SchemaError, match="Cannot render the default of Item.value"):
        build(style, ("value", default))


def test_set_defaults_render_the_same_every_time():
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Item")
    editor.add_field("Item", "tags", "set[str]", default={"c", "a", "b"})

    assert "{'a', 'b', 'c'}" in render_module(schema)


@both_styles
@pytest.mark.parametrize("default", [[], {}, set(), ([],)])
def test_instances_do_not_share_changeable_defaults(style, default):
    item = build(style, ("value", default))

    assert item().value == default
    assert item().value is not item().value


@both_styles
def test_field_names_do_not_hide_names_that_the_source_uses(style):
    item = build(style, ("field", "a"), ("decimal", 1), ("price", Decimal("2")), ("tags", []))

    assert (item().field, item().decimal, item().price, item().tags) == ("a", 1, Decimal("2"), [])


def test_dataclass_takes_a_late_required_field_by_keyword():
    item = build("dataclass", ("a", MISSING), ("b", 0), ("c", MISSING))

    assert item(1, c=2) == item(1, 0, c=2)
    with pytest.raises(TypeError, match="'c'"):
        item(1)


def test_namedtuple_keeps_positions_with_a_late_required_field():
    item = build("namedtuple", ("a", MISSING), ("b", 0), ("c", MISSING))

    assert item(1, c=2) == item(1, 0, 2) == (1, 0, 2)
    assert item._fields == ("a", "b", "c")
    assert repr(item(1, c=2)) == "Item(a=1, b=0, c=2)"
    with pytest.raises(TypeError, match=r"Item\(\) is missing required argument: 'c'"):
        item(1)


def test_namedtuple_with_a_constructor_still_works_like_a_namedtuple(monkeypatch):
    item = build("namedtuple", ("a", 0), ("b", MISSING), ("tags", []))
    value = item(b=1, tags=[2])

    assert value._replace(a=5) == (5, 1, [2])
    assert item._make([1, 2, 3]) == (1, 2, 3)
    assert copy.copy(value) == value
    assert pickle.loads(pickle.dumps(value)) == value
    assert type(value._replace(a=5)) is item


def inheritance_schema() -> tuple[Schema, SchemaEditor]:
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Base")
    editor.create_type("Child", base="Base")
    return schema, editor


@both_styles
def test_subtype_can_require_a_field_after_an_inherited_default(style):
    schema, editor = inheritance_schema()
    editor.add_field("Base", "a", "int", default=1)
    editor.add_field("Child", "b", "int")

    child = build_types(schema, style=style)["Child"](b=2)

    assert (child.a, child.b) == (1, 2)


@both_styles
def test_override_can_add_a_default_before_an_inherited_required_field(style):
    schema, editor = inheritance_schema()
    editor.add_field("Base", "a", "int")
    editor.add_field("Base", "b", "int")
    editor.add_field("Child", "a", "int", default=1)
    types = build_types(schema, style=style)

    assert types["Base"](1, 2).b == 2
    assert (types["Child"](b=2).a, types["Child"](b=2).b) == (1, 2)


def test_dataclass_imports_an_external_base():
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("DrawerJoint", base="codegen_samples.Joint")
    editor.add_field("DrawerJoint", "depth", "float")

    drawer = build_types(schema)["DrawerJoint"](depth=2.0)

    assert isinstance(drawer, Joint)
    assert (drawer.locked_at, drawer.depth) == (0.0, 2.0)


def test_external_bases_that_cannot_be_rendered_are_reported():
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Joint", base="Outside")
    editor.create_type("DrawerJoint", base="Joint")

    with pytest.raises(SchemaError, match="Give the full path of the class, such as 'package.module.Outside'"):
        render_module(schema)
    with pytest.raises(SchemaError, match="'Outside' is not in the schema, so its fields are unknown"):
        render_module(schema, style="namedtuple")
