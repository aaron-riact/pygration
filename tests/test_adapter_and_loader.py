from __future__ import annotations

from collections import namedtuple
from dataclasses import replace

import pytest

from pygration.adapters import CallbackAdapter
from pygration.loader import load_migrations, scaffold_migration
from pygration.manager import MigrationManager


Leaf = namedtuple("Leaf", ["name", "color"], defaults=["white"])
Branch = namedtuple("Branch", ["name", "children"])


def build_namedtuple_adapter() -> CallbackAdapter:
    return CallbackAdapter(
        is_node=lambda value: isinstance(value, Leaf | Branch),
        get_type_name=lambda value: type(value).__name__,
        get_fields=lambda value: value._asdict(),
        construct=lambda type_name, fields, types: (types or {"Leaf": Leaf, "Branch": Branch})[type_name](**fields),
    )


def test_callback_adapter_round_trips_namedtuple_graph():
    adapter = build_namedtuple_adapter()
    root = Branch(name="root", children=[Leaf(name="a")])

    snapshot = adapter.export(root, version=1)
    rebuilt = adapter.build(snapshot)

    assert snapshot.version == 1
    assert rebuilt == root


def test_export_keeps_temporary_nodes_distinct():
    class Wrapper:
        def __init__(self, name):
            self.name = name

    # Each Leaf exists only while its Wrapper is exported, so Python can give
    # the next Leaf the same id().
    adapter = CallbackAdapter(
        is_node=lambda value: isinstance(value, Leaf | Branch | Wrapper),
        get_type_name=lambda value: type(value).__name__,
        get_fields=lambda value: {"leaf": Leaf(value.name)} if isinstance(value, Wrapper) else value._asdict(),
        construct=lambda type_name, fields, types: fields.get("leaf") or fields.get("children") or fields["name"],
    )
    names = [f"leaf-{index}" for index in range(20)]

    snapshot = adapter.export(Branch(name="root", children=[Wrapper(name) for name in names]))

    assert adapter.build(snapshot) == names


def test_export_rejects_duplicate_identifiers():
    adapter = replace(build_namedtuple_adapter(), identifier_for=lambda value: type(value).__name__)

    with pytest.raises(ValueError, match="'Leaf' for more than one object"):
        adapter.export(Branch(name="root", children=[Leaf(name="a"), Leaf(name="b")]))


def test_export_rejects_dict_keys_that_collide_as_strings():
    adapter = build_namedtuple_adapter()

    with pytest.raises(ValueError, match="More than one dict key becomes '1'"):
        adapter.export(Branch(name="root", children={1: "a", "1": "b"}))


def test_scaffold_migration_creates_sequential_files(tmp_path):
    first = scaffold_migration(tmp_path, "create scene")
    second = scaffold_migration(tmp_path, "add leaf color")

    assert first.name == "m001_create_scene.py"
    assert second.name == "m002_add_leaf_color.py"
    assert "class Migration(Migration):" in first.read_text(encoding="utf-8")


def test_loader_and_manager_render_generated_types(tmp_path):
    (tmp_path / "m001_initial.py").write_text(
        "from pygration import Migration, SchemaEditor\n\n"
        "class Migration(Migration):\n"
        "    revision = '001'\n"
        "    description = 'initial'\n\n"
        "    def apply(self, editor: SchemaEditor) -> None:\n"
        "        editor.create_type('Leaf')\n"
        "        editor.add_field('Leaf', 'name', 'str')\n",
        encoding="utf-8",
    )
    (tmp_path / "m002_add_color.py").write_text(
        "from pygration import Migration, SchemaEditor, Snapshot\n\n"
        "class Migration(Migration):\n"
        "    revision = '002'\n"
        "    description = 'add color'\n\n"
        "    def apply(self, editor: SchemaEditor) -> None:\n"
        "        editor.add_field('Leaf', 'color', 'str', default='white')\n\n"
        "    def migrate_snapshot(self, snapshot: Snapshot) -> Snapshot:\n"
        "        for node in snapshot.walk():\n"
        "            if node.type_name == 'Leaf':\n"
        "                node.fields.setdefault('color', 'legacy-red')\n"
        "        return snapshot\n",
        encoding="utf-8",
    )

    manager = MigrationManager(load_migrations(tmp_path))
    source = manager.render_types(style="namedtuple")

    assert "class Leaf(NamedTuple):" in source
    assert "color: str = 'white'" in source
