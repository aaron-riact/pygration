from __future__ import annotations

from collections import namedtuple
from pathlib import Path

from pygration import CallbackAdapter, MigrationManager, load_migrations


LegacyLeaf = namedtuple("Leaf", ["name"])
LegacyBranch = namedtuple("Branch", ["name", "children"])


def build_adapter() -> CallbackAdapter:
    return CallbackAdapter(
        is_node=lambda value: isinstance(value, LegacyLeaf | LegacyBranch),
        get_type_name=lambda value: type(value).__name__,
        get_fields=lambda value: value._asdict(),
        construct=lambda type_name, fields, types: types[type_name](**fields),
    )


def main() -> None:
    adapter = build_adapter()
    migrations_dir = Path(__file__).with_name("scene_migrations")
    manager = MigrationManager(load_migrations(migrations_dir))

    legacy_scene = LegacyBranch(name="root", children=[LegacyLeaf(name="leaf-a")])
    snapshot = adapter.export(legacy_scene, version="001")
    migrated = manager.migrate_snapshot(snapshot)
    generated_types = manager.build_types(style="namedtuple")
    scene = adapter.build(migrated, types=generated_types)

    print(scene)


if __name__ == "__main__":
    main()