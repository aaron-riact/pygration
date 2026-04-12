"""Migration orchestration over schemas and normalized snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field

from pygration.codegen import build_types, render_module
from pygration.migration import Migration
from pygration.model import Snapshot
from pygration.schema import Schema, SchemaEditor


class VersionError(ValueError):
    """Raised when a requested migration range is invalid."""


@dataclass(slots=True)
class MigrationManager:
    """Replay migration history to derive schemas and migrate snapshots."""

    migrations: list[Migration]
    base_schema: Schema = field(default_factory=Schema)

    def __init__(self, migrations: list[Migration], base_schema: Schema | None = None):
        self.migrations = list(migrations)
        self.base_schema = base_schema.copy() if base_schema else Schema()

    @property
    def current_version(self) -> int:
        """Return the latest known schema version."""

        return len(self.migrations)

    def schema_at(self, version: int | None = None) -> Schema:
        """Replay schema mutations through the requested version."""

        target_version = self._resolve_version(version)
        schema = self.base_schema.copy()
        editor = SchemaEditor(schema)
        for migration in self.migrations[:target_version]:
            migration.apply(editor)
        return schema

    def migrate_snapshot(self, snapshot: Snapshot, *, to_version: int | None = None) -> Snapshot:
        """Apply data migrations from the snapshot version up to the target."""

        target_version = self._resolve_version(to_version)
        if snapshot.version > target_version:
            raise VersionError(
                f"Snapshot version {snapshot.version} is newer than target version {target_version}"
            )

        current = snapshot.copy()
        for index in range(current.version, target_version):
            migrated = self.migrations[index].migrate_snapshot(current)
            current = migrated.copy() if migrated is not current else migrated
            current.version = index + 1
        return current

    def render_types(self, *, version: int | None = None, style: str = "dataclass") -> str:
        """Render Python source for the schema at the requested version."""

        return render_module(self.schema_at(version), style=style)

    def build_types(self, *, version: int | None = None, style: str = "dataclass") -> dict[str, type[object]]:
        """Build runtime classes for the schema at the requested version."""

        return build_types(self.schema_at(version), style=style)

    def _resolve_version(self, version: int | None) -> int:
        target = self.current_version if version is None else version
        if target < 0 or target > self.current_version:
            raise VersionError(f"Version must be between 0 and {self.current_version}, got {target}")
        return target
