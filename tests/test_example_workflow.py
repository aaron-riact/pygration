from __future__ import annotations

from collections import namedtuple
from pathlib import Path

from pygration import CallbackAdapter, MigrationManager, load_migrations


LegacyLeaf = namedtuple("Leaf", ["name"])
LegacyBranch = namedtuple("Branch", ["name", "children"])


def test_namedtuple_example_workflow_migrates_to_latest_schema():
    adapter = CallbackAdapter(
        is_node=lambda value: isinstance(value, LegacyLeaf | LegacyBranch),
        get_type_name=lambda value: type(value).__name__,
        get_fields=lambda value: value._asdict(),
        construct=lambda type_name, fields, types: types[type_name](**fields),
    )
    manager = MigrationManager(load_migrations(Path("examples/scene_migrations")))

    legacy = LegacyBranch(name="root", children=[LegacyLeaf(name="leaf-a")])
    snapshot = adapter.export(legacy, version=1)
    migrated = manager.migrate_snapshot(snapshot)
    types = manager.build_types(style="namedtuple")
    current = adapter.build(migrated, types=types)

    assert current.node_id == 1
    assert current.children[0].color == "legacy-red"
    assert current.children[0].node_id == 2
