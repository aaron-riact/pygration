from __future__ import annotations

import random

import pytest

from pygration import (
    MISSING, IrreversibleError, Migration, MigrationEditor, MigrationManager, Node, Reference, Schema, SchemaError,
    Snapshot, ValidationError, VersionError,
)


def step(revision, migrate, parent=None) -> Migration:
    cls = type("Step", (Migration,), {"revision": revision, "parent": parent, "migrate": lambda self, m: migrate(m)})
    return cls()


def create_person(m):
    m.create_type("Person")
    m.add_field("Person", "name", "str")


def split_name(node):
    node.fields["first"], node.fields["last"] = node.fields["name"].split(" ")



def use_two_names(m):
    m.add_field("Person", "first", "str")
    m.add_field("Person", "last", "str")
    m.map_nodes("Person", split_name, inverse=lambda node: None)
    m.remove_field("Person", "name", restore=lambda node: f"{node.fields['first']} {node.fields['last']}")
    m.rename_type("Person", "Human")


def person(version="1", **fields) -> Snapshot:
    return Snapshot("p", {"p": Node("p", "Person", fields or {"name": "Ada Lovelace"})}, version)


def test_custom_steps_and_removed_fields_round_trip():
    manager = MigrationManager([step("1", create_person), step("2", use_two_names)])
    migrated = manager.migrate_snapshot(person())

    assert migrated.nodes["p"] == Node("p", "Human", {"first": "Ada", "last": "Lovelace"})
    assert manager.downgrade_snapshot(migrated, to_version="1") == person()
    assert migrated.version == "2"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m.remove_field("Person", "name"), "Removing Person.name loses its values"),
        (lambda m: m.map_nodes("Person", lambda node: None), "map_nodes step on 'Person' has no inverse"),
        (lambda m: m.map_snapshot(lambda snapshot: None), "map_snapshot step has no inverse"),
    ],
)
def test_lost_information_is_reported(change, message):
    manager = MigrationManager([step("1", create_person), step("2", change)])
    migrated = manager.migrate_snapshot(person())

    with pytest.raises(IrreversibleError, match=f"Migration '2' cannot be reversed: .*{message}"):
        manager.downgrade_snapshot(migrated, to_version="1")


def test_the_older_migration_form_cannot_be_reversed():
    class ByHand(Migration):
        revision = "2"

        def apply(self, editor):
            editor.add_field("Person", "age", "int", default=0)

    manager = MigrationManager([step("1", create_person), ByHand()])
    with pytest.raises(IrreversibleError, match="does not use migrate"):
        manager.downgrade_snapshot(manager.migrate_snapshot(person()), to_version="1")


def test_data_that_does_not_fit_the_old_schema_is_reported():
    manager = MigrationManager([
        step("1", create_person),
        step("2", lambda m: m.alter_field("Person", "name", annotation="str | None")),
        step("3", lambda m: m.create_type("Pet")),
    ])

    with pytest.raises(ValidationError, match="Reversing migration '2' produced invalid data"):
        manager.downgrade_snapshot(person("2", name=None), to_version="1")
    with pytest.raises(SchemaError, match="nodes q still use it"):
        pet = Snapshot("q", {"q": Node("q", "Pet")}, "3")
        manager.downgrade_snapshot(pet, to_version="2")
    with pytest.raises(VersionError, match="'1' does not come after version '2'"):
        manager.downgrade_snapshot(person("1"), to_version="2")


def test_a_merge_can_be_reversed_to_either_branch():
    def add(name):
        return lambda m: m.add_field("Person", name, "int", default=1)

    manager = MigrationManager([
        step("1", create_person),
        step("left", add("a"), "1"),
        step("right", add("b"), "1"),
        step("merge", lambda m: None, ("left", "right")),
    ])
    migrated = manager.migrate_snapshot(person())

    assert manager.downgrade_snapshot(migrated, to_version="left").nodes["p"].fields == {"name": "Ada Lovelace", "a": 1}
    assert manager.downgrade_snapshot(migrated, to_version="right").nodes["p"].fields == {"name": "Ada Lovelace", "b": 1}


def meaning(schema: Schema, snapshot: Snapshot) -> dict:
    """Return the data with every absent field replaced by its default."""

    return {
        node.identifier: (
            node.type_name,
            {
                name: node.fields.get(name, spec.default)
                for name, spec in schema.effective_fields(node.type_name).items()
            },
        )
        for node in snapshot.nodes.values()
    }


def random_step(m: MigrationEditor, snapshot: Snapshot, rng: random.Random, number: int) -> None:
    type_name = rng.choice(list(m.schema.types))
    fields = [name for name in m.schema.types[type_name].fields if name != "items"] or ["none"]
    field_name = rng.choice(fields)
    new_name = rng.choice(["shared", "common", f"f{number}"])
    match rng.randrange(7):
        case 0:
            m.create_type(f"T{number}", base=rng.choice([None, type_name]))
        case 1:
            m.rename_type(type_name, f"T{number}")
        case 2:
            m.delete_type(type_name)
        case 3:
            m.add_field(type_name, new_name, "int", default=number)
        case 4:
            m.rename_field(type_name, field_name, new_name)
        case 5:
            m.alter_field(type_name, field_name, default=rng.choice([MISSING, number]))
        case 6:
            values = {identifier: fields.get(field_name) for identifier, (_, fields) in meaning(m.schema, snapshot).items()}
            m.remove_field(type_name, field_name, restore=lambda node: values[node.identifier])


@pytest.mark.parametrize("seed", range(200))
def test_inverse_operations_restore_the_schema_and_the_data(seed):
    rng = random.Random(seed)
    snapshot = Snapshot("root", {"root": Node("root", "Root", {"items": [Reference(name) for name in "abc"]})})
    m = MigrationEditor(Schema(), snapshot)
    m.create_type("Root")
    m.add_field("Root", "items", "list[A]")
    m.create_type("A")
    m.add_field("A", "shared", "int", default=-1)
    m.create_type("B", base="A")
    m.create_type("C", base="B")
    m.add_field("C", "shared", "int", default=-2)
    m.add_field("C", "own", "int")
    snapshot.nodes |= {"a": Node("a", "A"), "b": Node("b", "B", {"shared": 7}), "c": Node("c", "C", {"own": 8})}

    history = []
    for number in range(25):
        before, data = m.schema.copy(), meaning(m.schema, snapshot)
        done = len(m.operations)
        try:
            random_step(m, snapshot, rng, number)
        except SchemaError:
            assert (m.schema, meaning(m.schema, snapshot)) == (before, data), "a rejected operation changed something"
        if len(m.operations) > done:
            history.append((before, data, m.operations[-1].inverse(before)))
        m.schema.validate(snapshot)

    for before, data, inverse in reversed(history):
        inverse.apply(m.schema, snapshot)
        assert m.schema == before
        assert meaning(m.schema, snapshot) == data
        m.schema.validate(snapshot)
