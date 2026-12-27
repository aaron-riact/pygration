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
from pygration import Migration, MigrationEditor


class Migration(Migration):
	revision = "001_create_scene_types"
	parent = ()
	description = "create scene types"

	def migrate(self, m: MigrationEditor) -> None:
		m.create_type("Leaf")
		m.add_field("Leaf", "name", "str")
		m.create_type("Branch")
		m.add_field("Branch", "name", "str")
		m.add_field("Branch", "children", "list[Branch | Leaf]", default=[])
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

snapshot = adapter.export(legacy_scene, version="001")
migrated = manager.migrate_snapshot(snapshot)
types = manager.build_types(style="namedtuple")
current_scene = adapter.build(migrated, types=types)
```

See [examples/namedtuple_workflow.py](examples/namedtuple_workflow.py) for a complete runnable example.

## Writing migrations

Each operation in `migrate` changes the schema and the data together:

```python
def migrate(self, m: MigrationEditor) -> None:
	m.rename_field("Leaf", "name", "label")
	m.add_field("Leaf", "size", "int", default=0)
	m.map_nodes("Leaf", set_size_from_label, inverse=lambda leaf: None)
	m.remove_field("Leaf", "color", restore=lambda leaf: "white")
```

- `add_field` writes the default into existing nodes. For a field without a default, set the value in `map_nodes`.
- `alter_field` does not change existing values. Pass `default=MISSING` to remove a default.
- `rename_type` also updates bases and annotations. `rename_field` also updates overrides in subtypes.
- `rename_field` rejects a rename of only the override. Rename the field on the base instead.
- `delete_type` fails while another type, or data that can be reached from the root, still uses the type.
- `map_nodes` runs custom code on each node of a type and its subtypes. `map_snapshot` runs it on the whole snapshot. Both must change the data in place. Put all code that needs data in these two, because `migrate` also runs without data to replay the schema.

The older form, `apply` for the schema and `migrate_snapshot` for the data, still works. One migration cannot use both forms.

### Validation

`migrate_snapshot` checks the data before the first migration and after each one. A `ValidationError` names the migration and lists every problem. Types that the schema does not define are not checked. Pass `validate=False` to skip the checks, or call `schema.validate(snapshot)` yourself.

### Versions and branches

A snapshot stores the `revision` of its last migration, so never change a revision after data was saved with it. Version `0` is the state before the first migration. Older snapshots that store a number are accepted while the history has no branches.

Files must have names like `m001_add_color.py`; `pygration new` creates them. A migration without a `revision` is named after its file (`001_add_color`). A migration without a `parent` follows the file with the previous number, so gaps and duplicates are errors there.

`parent` names the revision that a migration follows. If two people add a migration after the same parent, the history has two latest revisions and pygration reports an error. Join them with a merge migration:

```bash
pygration new "merge scene changes" --merge --directory migrations
```

`pygration new` loads the existing migrations to find the parent, so they must import without errors. If merged branches give different schemas depending on their order, `migrate_snapshot` raises `VersionError` for data from a branch that would run in the other order.

### Reversing migrations

```python
older = manager.downgrade_snapshot(snapshot, to_version="001")
```

Values of fields that the older version does not have are lost. Two steps need your help, and raise `IrreversibleError` without it: `remove_field` needs `restore`, and `map_nodes` or `map_snapshot` needs `inverse`. Migrations in the older form cannot be reversed.

## Generated types

`--style dataclass` (the default) writes frozen dataclasses with real inheritance. `--style namedtuple` writes `NamedTuple` classes, which contain all inherited fields. A base is always written before its subtypes.

- **Required field after a default.** A dataclass takes this field by keyword only: `Leaf("a", size=2)`. A named tuple keeps the field position, and raises `TypeError` if the value is missing.
- **Changeable defaults.** Each instance gets its own copy of a default such as `[]`.
- **Default values.** Defaults can be plain values, containers, enum members, paths, importable classes and functions, and values whose `repr` recreates them, such as `Decimal("1.5")`. Other defaults raise `SchemaError`.
- **Annotations.** Write an annotation as text (`"list[Leaf]"`) or as a Python type (`list[Decimal]`). The source imports the modules that a Python type needs. A class defined inside a function raises `SchemaError`, because it cannot be imported.
- **Base outside the schema.** For dataclasses, give the full path of the class: `create_type("DrawerJoint", base="scene.joints.Joint")`. The base must be a frozen dataclass or a normal class. A name without a module raises `SchemaError`. Named tuples cannot be generated for such a type, because the fields of the base are unknown.

If a named tuple needs one of the first two rules, the generated class extends a private `NamedTuple` and has its own constructor. Its `_field_defaults` is then empty.

## Exporting objects

`CallbackAdapter.export` raises `ValueError` where data would otherwise be lost: if `identifier_for` returns the same identifier for two objects, or if two dict keys become the same string, such as `1` and `"1"`. Dict keys always become strings.

## Library surface

- `Migration`: base class for migrations
- `MigrationEditor`: ActiveRecord-style DSL that changes the schema and the data
- `SchemaEditor`: the same DSL for the schema only
- `MigrationManager`: schema replay, snapshot migration and reversal, and type generation
- `CallbackAdapter`: generic bridge for consumer-owned classes
- `load_migrations` and `scaffold_migration`: filesystem workflow helpers
- `SchemaError`, `ValidationError`, `VersionError` and `IrreversibleError`: all are subclasses of `ValueError`

## Upgrading existing code

- `Snapshot.version` and `MigrationManager.current_version` are now revision names such as `"001"`, not numbers.
- Migrations passed directly to `MigrationManager` need a unique `revision`.
- `migrate_snapshot` now validates data. Pass `validate=False` to keep the old behavior.
- Migration files with an invalid name, a gap or a duplicate number are no longer accepted silently.
- `delete_type` now fails if an annotation of another type uses the type.
- `rename_field` now also renames overrides in subtypes.
- Named tuples for a type with a base outside the schema now raise `SchemaError`. Before, the inherited fields were left out.

## Current constraints

- The built-in `CallbackAdapter` supports arbitrary acyclic object graphs and preserves shared references.
- Cyclic object graph reification is intentionally out of scope for the first publishable version because it requires a two-phase construction protocol.
- Generated runtime classes are available as frozen dataclasses or `NamedTuple` classes.

## Development

Install dev dependencies and run the test suite:

```bash
python -m pip install -e .[dev]
pytest -q
```

The canonical migration example lives in [examples/scene_migrations](examples/scene_migrations).

