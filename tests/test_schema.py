from pygration.model import Node, Reference, Snapshot
from pygration.schema import MISSING, Schema, SchemaEditor, SchemaError


def test_schema_editor_tracks_ordered_mutations():
    schema = Schema()
    editor = SchemaEditor(schema)

    editor.create_type("Leaf")
    editor.add_field("Leaf", "name", "str")
    editor.add_field("Leaf", "color", "str", default="white")
    editor.rename_field("Leaf", "color", "fill")
    editor.alter_field("Leaf", "fill", default="red")

    leaf = schema.types["Leaf"]
    assert list(leaf.fields) == ["name", "fill"]
    assert leaf.fields["name"].default is MISSING
    assert leaf.fields["fill"].default == "red"


def test_schema_editor_rejects_invalid_operations():
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Leaf")
    editor.add_field("Leaf", "name", "str")

    try:
        editor.add_field("Leaf", "name", "str")
    except SchemaError as error:
        assert "already exists" in str(error)
    else:
        raise AssertionError("Expected SchemaError when adding a duplicate field")


def test_snapshot_walk_follows_graph_references_once():
    snapshot = Snapshot(
        root="branch-1",
        version=1,
        nodes={
            "branch-1": Node(
                identifier="branch-1",
                type_name="Branch",
                fields={
                    "children": [Reference("leaf-1"), Reference("leaf-1")],
                    "metadata": {"primary": Reference("leaf-2")},
                },
            ),
            "leaf-1": Node(identifier="leaf-1", type_name="Leaf", fields={"name": "A"}),
            "leaf-2": Node(identifier="leaf-2", type_name="Leaf", fields={"name": "B"}),
        },
    )

    assert [node.identifier for node in snapshot.walk()] == ["branch-1", "leaf-2", "leaf-1"]


def test_snapshot_copy_isolated_from_mutation():
    original = Snapshot(
        root="leaf-1",
        nodes={"leaf-1": Node(identifier="leaf-1", type_name="Leaf", fields={"name": "A"})},
    )

    copied = original.copy()
    copied.nodes["leaf-1"].fields["name"] = "B"

    assert original.nodes["leaf-1"].fields["name"] == "A"