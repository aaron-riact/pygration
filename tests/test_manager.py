from dataclasses import FrozenInstanceError

from pygration.manager import MigrationManager, VersionError
from pygration.migration import Migration
from pygration.model import Node, Snapshot
from pygration.schema import SchemaEditor


class CreateSceneTypes(Migration):
    revision = "001"
    description = "Create the initial scene types"

    def apply(self, editor: SchemaEditor) -> None:
        editor.create_type("Leaf")
        editor.add_field("Leaf", "name", "str")
        editor.create_type("Branch")
        editor.add_field("Branch", "name", "str")


class AddLeafColor(Migration):
    revision = "002"
    description = "Add a color field to leaves"

    def apply(self, editor: SchemaEditor) -> None:
        editor.add_field("Leaf", "color", "str", default="white")

    def migrate_snapshot(self, snapshot: Snapshot) -> Snapshot:
        migrated = snapshot.copy()
        for node in migrated.walk():
            if node.type_name == "Leaf":
                node.fields.setdefault("color", "legacy-red")
        return migrated


def test_manager_replays_schema_and_snapshot_versions():
    manager = MigrationManager([CreateSceneTypes(), AddLeafColor()])
    snapshot = Snapshot(
        root="leaf-1",
        version=1,
        nodes={"leaf-1": Node(identifier="leaf-1", type_name="Leaf", fields={"name": "A"})},
    )

    schema = manager.schema_at()
    migrated = manager.migrate_snapshot(snapshot)

    assert list(schema.types["Leaf"].fields) == ["name", "color"]
    assert migrated.version == "002"
    assert migrated.nodes["leaf-1"].fields["color"] == "legacy-red"


def test_manager_builds_frozen_dataclasses_from_schema_history():
    manager = MigrationManager([CreateSceneTypes(), AddLeafColor()])
    types = manager.build_types(style="dataclass")

    leaf = types["Leaf"](name="A", color="blue")
    assert leaf.name == "A"
    assert leaf.color == "blue"

    try:
        leaf.color = "green"
    except FrozenInstanceError:
        pass
    else:
        raise AssertionError("Generated dataclasses should be frozen")


def test_manager_renders_namedtuple_source():
    manager = MigrationManager([CreateSceneTypes(), AddLeafColor()])
    source = manager.render_types(style="namedtuple")

    assert "class Leaf(NamedTuple):" in source
    assert "color: str = 'white'" in source


class CreateJointHierarchy(Migration):
    revision = "003"
    description = "Introduce a Joint base type and a DrawerJoint subtype"

    def apply(self, editor: SchemaEditor) -> None:
        editor.create_type("Joint")
        editor.add_field("Joint", "locked_at", "float", default=0.0)
        editor.create_type("DrawerJoint", base="Joint")
        editor.add_field("DrawerJoint", "type", "str", default="prismatic")


def test_manager_builds_real_inheritance_for_dataclass_style():
    manager = MigrationManager([CreateJointHierarchy()])
    types = manager.build_types(style="dataclass")

    drawer_joint = types["DrawerJoint"](locked_at=0.5, type="revolute")
    assert isinstance(drawer_joint, types["Joint"])
    assert drawer_joint.locked_at == 0.5
    assert drawer_joint.type == "revolute"


def test_manager_flattens_inheritance_for_namedtuple_style():
    manager = MigrationManager([CreateJointHierarchy()])
    source = manager.render_types(style="namedtuple")

    assert "class DrawerJoint(NamedTuple):" in source
    assert "locked_at: float = 0.0" in source.split("class DrawerJoint(NamedTuple):")[1]


def test_manager_rejects_invalid_version_ranges():
    manager = MigrationManager([CreateSceneTypes()])

    try:
        manager.schema_at(3)
    except VersionError as error:
        assert "between 0 and 1" in str(error)
    else:
        raise AssertionError("Expected a VersionError for an invalid version")