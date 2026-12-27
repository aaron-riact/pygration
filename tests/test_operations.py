from __future__ import annotations

import random

import pytest

from pygration import (
    MISSING, Migration, MigrationEditor, MigrationManager, Node, Reference, Schema, SchemaError, Snapshot,
)


def scene() -> tuple[MigrationEditor, Snapshot]:
    """Shape has a color. Circle inherits it, Square overrides it."""

    snapshot = Snapshot("scene", {"scene": Node("scene", "Scene", {"shapes": [Reference("c"), Reference("s")]})})
    m = MigrationEditor(Schema(), snapshot)
    m.create_type("Shape")
    m.add_field("Shape", "color", "str", default="white")
    m.create_type("Circle", base="Shape")
    m.create_type("Square", base="Shape")
    m.add_field("Square", "color", "str", default="black")
    m.create_type("Scene")
    m.add_field("Scene", "shapes", "list[Shape]")
    snapshot.nodes |= {"c": Node("c", "Circle"), "s": Node("s", "Square")}
    m.schema.validate(snapshot)
    return m, snapshot


def test_rename_type_changes_nodes():
    m, snapshot = scene()
    m.rename_type("Circle", "Disc")

    assert snapshot.nodes["c"].type_name == "Disc"
    m.schema.validate(snapshot)


def test_add_field_writes_the_default_into_inheriting_nodes():
    m, snapshot = scene()
    m.add_field("Shape", "tags", "list[str]", default=[])
    snapshot.nodes["c"].fields["tags"].append("round")

    assert snapshot.nodes["s"].fields["tags"] == []
    assert m.schema.types["Shape"].fields["tags"].default == []


def test_required_field_needs_a_value_from_the_migration():
    m, snapshot = scene()
    m.add_field("Shape", "area", "float")
    with pytest.raises(ValueError, match="no value for required field 'area'"):
        m.schema.validate(snapshot)

    m.map_nodes("Shape", lambda node: node.fields.update(area=1.0))
    m.schema.validate(snapshot)


def test_overriding_a_field_keeps_the_inherited_meaning():
    m, snapshot = scene()
    m.add_field("Circle", "color", "str", default="green")

    assert snapshot.nodes["c"].fields["color"] == "white"


def test_removing_an_override_keeps_its_values():
    m, snapshot = scene()
    m.remove_field("Square", "color")

    assert snapshot.nodes["s"].fields["color"] == "black"


def test_removing_a_field_skips_subtypes_that_override_it():
    m, snapshot = scene()
    for identifier in "cs":
        snapshot.nodes[identifier].fields["color"] = "red"
    m.remove_field("Shape", "color")

    assert snapshot.nodes["c"].fields == {}
    assert snapshot.nodes["s"].fields == {"color": "red"}
    m.schema.validate(snapshot)


def test_renaming_a_field_includes_overrides():
    m, snapshot = scene()
    snapshot.nodes["s"].fields["color"] = "red"
    m.rename_field("Shape", "color", "fill")

    assert list(m.schema.types["Square"].fields) == ["fill"]
    assert snapshot.nodes["s"].fields == {"fill": "red"}
    m.schema.validate(snapshot)


def test_ambiguous_field_renames_are_rejected():
    m, _ = scene()
    with pytest.raises(SchemaError, match="overrides a field of 'Shape'"):
        m.rename_field("Square", "color", "fill")

    m.add_field("Square", "fill", "str", default="")
    with pytest.raises(SchemaError, match="'fill' already exists on 'Square'"):
        m.rename_field("Shape", "color", "fill")


def test_changing_a_default_does_not_change_old_data():
    m, snapshot = scene()
    m.alter_field("Shape", "color", default="blue")

    assert snapshot.nodes["c"].fields["color"] == "white"
    assert "color" not in snapshot.nodes["s"].fields


def test_alter_field_can_remove_a_default():
    m, snapshot = scene()
    m.alter_field("Shape", "color", default=MISSING)

    assert not m.schema.types["Shape"].fields["color"].has_default
    m.schema.validate(snapshot)


def test_delete_type_checks_the_data():
    m, snapshot = scene()
    with pytest.raises(SchemaError, match="nodes c still use it"):
        m.delete_type("Circle")

    m.map_nodes("Scene", lambda node: node.fields["shapes"].pop(0))
    m.delete_type("Circle")
    assert set(snapshot.nodes) == {"scene", "s"}


def test_map_snapshot_rejects_a_replacement():
    m, _ = scene()
    m.map_snapshot(lambda snapshot: snapshot)
    with pytest.raises(TypeError, match="must change the snapshot it receives"):
        m.map_snapshot(lambda snapshot: Snapshot("x", {}))


def test_operations_run_in_order_and_schema_replay_skips_custom_code():
    calls = []

    class Split(Migration):
        revision = "001"

        def migrate(self, m):
            m.create_type("Person")
            m.add_field("Person", "name", "str", default="")
            m.map_nodes("Person", lambda node: calls.append(node.identifier))

    MigrationManager([Split()]).schema_at()
    assert calls == []


def test_a_migration_uses_exactly_one_form():
    class Neither(Migration):
        revision = "neither"

    class Both(Migration):
        revision = "both"

        def migrate(self, m):
            pass

        def apply(self, editor):
            pass

    with pytest.raises(TypeError, match="'neither' must define migrate"):
        MigrationManager([Neither()]).schema_at()
    with pytest.raises(TypeError, match="'both' must not combine"):
        MigrationManager([Both()]).schema_at()


def random_step(m: MigrationEditor, rng: random.Random, number: int) -> None:
    """Try one random operation. The editor may reject it."""

    types = list(m.schema.types)
    type_name = rng.choice(types)
    # "items" is the only field that is not an int, so leave it alone.
    fields = [name for name in m.schema.types[type_name].fields if name != "items"] or ["none"]
    field_name = rng.choice(fields)
    match rng.randrange(8):
        case 0:
            m.create_type(f"T{number}", base=rng.choice([None, *types]))
        case 1:
            m.rename_type(type_name, f"T{number}")
        case 2:
            m.delete_type(type_name)
        case 3:
            m.add_field(type_name, f"f{number}", "int", default=number)
        case 4:
            m.add_field(type_name, rng.choice(["shared", "common"]), "int", default=number)
        case 5:
            m.rename_field(type_name, field_name, rng.choice(["shared", "common", f"f{number}"]))
        case 6:
            m.remove_field(type_name, field_name)
        case 7:
            m.alter_field(type_name, field_name, default=rng.choice([MISSING, number]))


@pytest.mark.parametrize("seed", range(200))
def test_valid_data_stays_valid_after_any_operation(seed):
    rng = random.Random(seed)
    nodes = {"root": Node("root", "Root", {"items": []})}
    m = MigrationEditor(Schema(), Snapshot("root", nodes))
    m.create_type("Item")
    m.create_type("Root")
    m.add_field("Root", "items", "list[Any]")

    for number in range(30):
        try:
            random_step(m, rng, number)
        except SchemaError:
            pass
        type_name = rng.choice(list(m.schema.types))
        if type_name != nodes["root"].type_name and "items" in nodes["root"].fields:
            required = {
                name: number for name, spec in m.schema.effective_fields(type_name).items() if not spec.has_default
            }
            if "items" not in required:
                nodes[f"n{number}"] = Node(f"n{number}", type_name, required)
                nodes["root"].fields["items"].append(Reference(f"n{number}"))
        m.schema.validate(Snapshot("root", nodes))
