from __future__ import annotations

import pytest

from pygration import Migration, MigrationManager, Node, Reference, Schema, SchemaEditor, Snapshot, ValidationError
from pygration.validation import find_problems


def schema_with_field(annotation, **options) -> Schema:
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Leaf")
    editor.create_type("Bud", base="Leaf")
    editor.create_type("Stone")
    editor.create_type("Root")
    editor.add_field("Root", "value", annotation, **options)
    return schema


def snapshot_with_value(**fields) -> Snapshot:
    return Snapshot(
        root="root",
        nodes={
            "root": Node("root", "Root", fields),
            "leaf": Node("leaf", "Leaf"),
            "bud": Node("bud", "Bud"),
            "stone": Node("stone", "Stone"),
        },
    )


LEAF, BUD, STONE = Reference("leaf"), Reference("bud"), Reference("stone")


@pytest.mark.parametrize(
    ("annotation", "good", "bad"),
    [
        ("int", 1, "1"),
        ("float", 1, "1"),
        ("str", "a", None),
        ("str | None", None, 1),
        ("Leaf", LEAF, STONE),
        ("Leaf", BUD, "leaf"),
        ("Bud", BUD, LEAF),
        ("list[Leaf]", [LEAF, BUD], [LEAF, STONE]),
        ("list[int]", [], (1,)),
        ("Sequence[int]", (1,), "1"),
        ("dict[str, int]", {"a": 1}, {"a": "b"}),
        ("tuple[int, str]", (1, "a"), (1,)),
        ("tuple[int, ...]", (1, 2, 3), (1, "a")),
        ("Literal['a', 1]", 1, True),
        (list[int], [1], ["a"]),
    ],
)
def test_field_values_are_checked(annotation, good, bad):
    schema = schema_with_field(annotation)

    assert find_problems(schema, snapshot_with_value(value=good)) == []
    assert len(find_problems(schema, snapshot_with_value(value=bad))) == 1


@pytest.mark.parametrize("annotation", ["Any", "Decimal", "Callable[[int], str]", "Annotated[int, 'metre']"])
def test_types_outside_the_schema_are_not_checked(annotation):
    assert find_problems(schema_with_field(annotation), snapshot_with_value(value=object())) == []


def test_field_names_are_checked():
    required, optional = schema_with_field("int"), schema_with_field("int", default=0)

    assert find_problems(required, snapshot_with_value()) == ["Root 'root' has no value for required field 'value'"]
    assert find_problems(optional, snapshot_with_value()) == []
    assert find_problems(optional, snapshot_with_value(other=1)) == ["Root 'root' has unknown field 'other'"]


def test_broken_graphs_are_reported():
    schema = schema_with_field("Any")
    snapshot = snapshot_with_value(value=[Reference("gone"), LEAF])
    snapshot.nodes["leaf"].type_name = "Moss"

    assert find_problems(schema, snapshot) == [
        "Root 'root' refers to missing node 'gone'",
        "Moss 'leaf' has a type that is not in the schema",
    ]
    assert find_problems(schema, Snapshot("gone", {})) == ["root node 'gone' does not exist"]


def test_fields_of_an_external_base_are_allowed():
    schema = Schema()
    SchemaEditor(schema).create_type("DrawerJoint", base="Joint")

    assert find_problems(schema, Snapshot("j", {"j": Node("j", "DrawerJoint", {"locked_at": 1.0})})) == []


class CreateRoot(Migration):
    revision = "create"

    def apply(self, editor):
        editor.create_type("Root")
        editor.add_field("Root", "a", "int")


class ForgottenRename(Migration):
    revision = "forgotten"

    def apply(self, editor):
        editor.rename_field("Root", "a", "b")


def test_manager_names_the_migration_that_broke_the_data():
    manager = MigrationManager([CreateRoot(), ForgottenRename()])
    good = Snapshot("r", {"r": Node("r", "Root", {"a": 1})}, 1)

    with pytest.raises(ValidationError, match="Migration 'forgotten' produced invalid data") as caught:
        manager.migrate_snapshot(good)

    assert len(caught.value.problems) == 2
    assert manager.migrate_snapshot(good, validate=False).nodes["r"].fields == {"a": 1}


def test_manager_checks_the_input_snapshot():
    manager = MigrationManager([CreateRoot(), ForgottenRename()])

    with pytest.raises(ValidationError, match="Snapshot does not match version 'create'"):
        manager.migrate_snapshot(Snapshot("r", {"r": Node("r", "Root", {"a": "text"})}, 1))
