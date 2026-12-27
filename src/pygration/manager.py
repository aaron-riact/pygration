"""Migration orchestration over schemas and normalized snapshots."""

from __future__ import annotations

from collections.abc import Iterable

from pygration.codegen import build_types, render_module
from pygration.history import History, VersionError
from pygration.migration import Migration
from pygration.model import Snapshot, Version
from pygration.schema import Schema

__all__ = ["MigrationManager", "VersionError"]


class MigrationManager:
    """Replay migration history to derive schemas and migrate snapshots."""

    def __init__(self, migrations: list[Migration], base_schema: Schema | None = None):
        self.migrations = list(migrations)
        self.base_schema = base_schema.copy() if base_schema else Schema()
        self.history = History(self.migrations)

    @property
    def current_version(self) -> Version:
        """Return the latest revision name, or 0 if there are no migrations."""

        return self.history.head

    def schema_at(self, version: Version | None = None) -> Schema:
        """Replay schema mutations through the requested version."""

        return self._replay(self.history.through(self.history.resolve(version)))

    def migrate_snapshot(self, snapshot: Snapshot, *, to_version: Version | None = None, validate: bool = True) -> Snapshot:
        """Apply data migrations from the snapshot version up to the target.

        The snapshot is checked against the schema before the first migration
        and after each one, so an error names the migration that caused it.
        Pass ``validate=False`` for data that the schema describes only partly.
        """

        start, target = self.history.resolve(snapshot.version), self.history.resolve(to_version)
        applied, pending = self.history.through(start), self.history.between(start, target)
        self._check_order(applied + pending, target)

        current = snapshot.copy()
        current.version = start
        schema = self._replay(applied)
        if validate:
            schema.validate(current, context=f"Snapshot does not match version {start!r}:")
        for migration in pending:
            current = migration.run(schema, current)
            current.version = migration.revision
            if validate:
                schema.validate(current, context=f"Migration {migration.revision!r} produced invalid data:")
        return current

    def downgrade_snapshot(self, snapshot: Snapshot, *, to_version: Version, validate: bool = True) -> Snapshot:
        """Reverse data migrations from the snapshot version back to an earlier one.

        Values of fields that did not exist in the earlier version are lost.
        Raises ``IrreversibleError`` before changing any data if a migration
        does not say how to restore what it removed.
        """

        start, target = self.history.resolve(snapshot.version), self.history.resolve(to_version)
        kept, undone = self.history.through(target), self.history.between(target, start)
        self._check_order(kept + undone, start)

        schema = self._replay(kept)
        steps = [(migration, migration.inverse_operations(schema)) for migration in undone]

        current = snapshot.copy()
        if validate:
            schema.validate(current, context=f"Snapshot does not match version {start!r}:")
        for migration, operations in reversed(steps):
            for operation in operations:
                operation.apply(schema, current)
            if validate:
                schema.validate(current, context=f"Reversing migration {migration.revision!r} produced invalid data:")
        current.version = target
        return current

    def render_types(self, *, version: Version | None = None, style: str = "dataclass") -> str:
        """Render Python source for the schema at the requested version."""

        return render_module(self.schema_at(version), style=style)

    def build_types(self, *, version: Version | None = None, style: str = "dataclass") -> dict[str, type[object]]:
        """Build runtime classes for the schema at the requested version."""

        return build_types(self.schema_at(version), style=style)

    def _replay(self, migrations: Iterable[Migration]) -> Schema:
        schema = self.base_schema.copy()
        for migration in migrations:
            migration.run(schema)
        return schema

    def _check_order(self, migrations: list[Migration], target: Version) -> None:
        """Reject merged branches whose result depends on which branch runs first."""

        usual = self.history.through(target)
        if migrations != usual and not self._replay(migrations).same_types(self._replay(usual)):
            raise VersionError(f"Branches merged in {target!r} give different schemas depending on their order")
