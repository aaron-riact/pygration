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


def test_effective_fields_resolves_base_chain_root_first():
    schema = Schema()
    editor = SchemaEditor(schema)

    editor.create_type("Physical")
    editor.add_field("Physical", "label", "str", default="")
    editor.create_type("Joint", base="Physical")
    editor.add_field("Joint", "locked_at", "float", default=0.0)
    editor.create_type("DrawerJoint", base="Joint")
    editor.add_field("DrawerJoint", "type", "str", default="prismatic")

    resolved = schema.effective_fields("DrawerJoint")
    assert list(resolved) == ["label", "locked_at", "type"]


def test_effective_fields_lets_subclass_override_default_in_place():
    schema = Schema()
    editor = SchemaEditor(schema)

    editor.create_type("Joint")
    editor.add_field("Joint", "locked_at", "float", default=0.0)
    editor.create_type("DrawerJoint", base="Joint")
    editor.add_field("DrawerJoint", "locked_at", "float", default=1.0)

    resolved = schema.effective_fields("DrawerJoint")
    assert list(resolved) == ["locked_at"]
    assert resolved["locked_at"].default == 1.0


def test_create_type_rejects_missing_base():
    schema = Schema()
    editor = SchemaEditor(schema)

    try:
        editor.create_type("DrawerJoint", base="Joint")
    except SchemaError as error:
        assert "does not exist" in str(error)
    else:
        raise AssertionError("Expected SchemaError for a missing base type")


def test_delete_type_rejects_types_with_dependents():
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Joint")
    editor.create_type("DrawerJoint", base="Joint")

    try:
        editor.delete_type("Joint")
    except SchemaError as error:
        assert "DrawerJoint" in str(error)
    else:
        raise AssertionError("Expected SchemaError when deleting a type with dependents")


def test_rename_type_updates_subclass_base_references():
    schema = Schema()
    editor = SchemaEditor(schema)
    editor.create_type("Joint")
    editor.create_type("DrawerJoint", base="Joint")

    editor.rename_type("Joint", "MovableJoint")

    assert schema.types["DrawerJoint"].base == "MovableJoint"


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