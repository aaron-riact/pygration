# pygration

`pygration` is a migration-first Python library for evolving Python object models without coupling migrations to a storage format.

The library works in three layers:

1. Migrations mutate a small schema DSL with operations such as `create_type`, `add_field`, and `rename_field`.
2. Adapters normalize consumer-owned Python instances into an in-memory snapshot graph made of typed nodes and references.
3. The migration manager replays schema history, migrates normalized snapshots, and renders or builds runtime classes from the resulting schema.

That design keeps the migration engine focused on deserialized Python instances rather than YAML, JSON, SQL, or any other persistence mechanism.

## Why this exists

The original proof of concept in this repository focused on immutable namedtuple scene graphs loaded from YAML. The reusable part of that idea was not YAML and not namedtuples. It was the workflow:

- create a new migration
- express schema changes as a sequence of mutations
- migrate old object graphs forward
- generate current runtime classes from the recorded history

`pygration` generalizes that workflow for any consumer-owned Python classes that can be adapted into a normalized graph.

## Quick start

Create a migration stub:

```bash
pygration new "create scene types" --directory migrations
```

Implement the migration:

```python
from pygration import Migration, SchemaEditor


class Migration(Migration):
	revision = "001"
	description = "create scene types"

	def apply(self, editor: SchemaEditor) -> None:
		editor.create_type("Leaf")
		editor.add_field("Leaf", "name", "str")
		editor.create_type("Branch")
		editor.add_field("Branch", "name", "str")
		editor.add_field("Branch", "children", "list[Branch | Leaf]", default=[])
```

Render generated runtime classes from the migration history:

```bash
pygration render --directory migrations --output generated_types.py --style namedtuple
```

Migrate existing Python instances by adapting them into a snapshot graph:

```python
from collections import namedtuple

from pygration import CallbackAdapter, MigrationManager, load_migrations

Leaf = namedtuple("Leaf", ["name"])
Branch = namedtuple("Branch", ["name", "children"])

adapter = CallbackAdapter(
	is_node=lambda value: isinstance(value, Leaf | Branch),
	get_type_name=lambda value: type(value).__name__,
	get_fields=lambda value: value._asdict(),
	construct=lambda type_name, fields, types: types[type_name](**fields),
)

manager = MigrationManager(load_migrations("examples/scene_migrations"))
legacy_scene = Branch(name="root", children=[Leaf(name="leaf-a")])

snapshot = adapter.export(legacy_scene, version=1)
migrated = manager.migrate_snapshot(snapshot)
types = manager.build_types(style="namedtuple")
current_scene = adapter.build(migrated, types=types)
```

See [examples/namedtuple_workflow.py](examples/namedtuple_workflow.py) for a complete runnable example.

## Generated types

`--style dataclass` (the default) writes frozen dataclasses with real inheritance. `--style namedtuple` writes `NamedTuple` classes, which contain all inherited fields.

- **Required field after a default.** A dataclass takes this field by keyword only: `Leaf("a", size=2)`. A named tuple keeps the field position, and raises `TypeError` if the value is missing.
- **Changeable defaults.** Each instance gets its own copy of a default such as `[]`.
- **Default values.** Defaults can be plain values, containers, enum members, paths, importable classes and functions, and values whose `repr` recreates them, such as `Decimal("1.5")`. Other defaults raise `SchemaError`.
- **Base outside the schema.** For dataclasses, give the full path of the class: `create_type("DrawerJoint", base="scene.joints.Joint")`. The base must be a frozen dataclass or a normal class. A name without a module raises `SchemaError`. Named tuples cannot be generated for such a type, because the fields of the base are unknown.

If a named tuple needs one of the first two rules, the generated class extends a private `NamedTuple` and has its own constructor. Its `_field_defaults` is then empty.

## Library surface

- `Migration`: base class for schema and snapshot migrations
- `SchemaEditor`: ActiveRecord-style mutation DSL for types and fields
- `MigrationManager`: schema replay, snapshot migration, and type generation
- `CallbackAdapter`: generic bridge for consumer-owned classes
- `load_migrations` and `scaffold_migration`: filesystem workflow helpers

## Current constraints

- The built-in `CallbackAdapter` supports arbitrary acyclic object graphs and preserves shared references.
- Cyclic object graph reification is intentionally out of scope for the first publishable version because it requires a two-phase construction protocol.
- Generated runtime classes are available as frozen dataclasses or `NamedTuple` classes.

## Known issues

- **Subclass created before its base.** The `dataclass` style writes types in creation order, so the source raises `NameError` when it runs. Workaround: call `create_type` for the base first.

## Development

Install dev dependencies and run the test suite:

```bash
python -m pip install -e .[dev]
pytest -q
```

The canonical migration example lives in [examples/scene_migrations](examples/scene_migrations).

