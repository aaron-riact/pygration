"""Migration base class."""

from __future__ import annotations

from pygration.model import Snapshot
from pygration.operations import IrreversibleError, Operation
from pygration.schema import MigrationEditor, Schema, SchemaEditor


class Migration:
    """Base class for migration definitions.

    Define ``migrate`` to change the schema and the data with the same
    operations.

    The older form is still supported: ``apply`` changes only the schema, and
    ``migrate_snapshot`` must bring the data to the same shape by hand. A
    migration uses one form or the other, never both.

    ``revision`` is a unique name that must never change, because snapshots
    store it. ``parent`` names the revision this one follows. A migration that
    merges branches has a tuple of parents. Without a ``parent``, a migration
    follows the one before it.
    """

    revision: str = ""
    parent: str | tuple[str, ...] | None = None
    description: str = ""

    def migrate(self, m: MigrationEditor) -> None:
        """Describe this revision step for both the schema and the data."""

        raise NotImplementedError

    def apply(self, editor: SchemaEditor) -> None:
        """Mutate only the schema to describe this revision step."""

        raise NotImplementedError

    def migrate_snapshot(self, snapshot: Snapshot) -> Snapshot:
        """Transform normalized object data to match ``apply``.

        The default behavior is intentionally a no-op because not every schema
        change requires a data rewrite.
        """

        return snapshot

    @property
    def is_paired(self) -> bool:
        """Tell whether this migration uses ``migrate``."""

        cls = type(self)
        paired = cls.migrate is not Migration.migrate
        by_hand = cls.apply is not Migration.apply or cls.migrate_snapshot is not Migration.migrate_snapshot
        if paired and by_hand:
            raise TypeError(f"Migration {self.revision!r} must not combine migrate() with apply() or migrate_snapshot()")
        if not paired and cls.apply is Migration.apply:
            raise TypeError(f"Migration {self.revision!r} must define migrate()")
        return paired

    def run(self, schema: Schema, snapshot: Snapshot | None = None) -> Snapshot | None:
        """Apply this step to the schema in place, and return the migrated snapshot if one is given."""

        if self.is_paired:
            self.migrate(MigrationEditor(schema, snapshot))
            return snapshot
        self.apply(SchemaEditor(schema))
        if snapshot is None:
            return None
        migrated = self.migrate_snapshot(snapshot)
        return migrated if migrated is snapshot else migrated.copy()

    def inverse_operations(self, schema: Schema) -> list[Operation]:
        """Apply this step to the schema in place, and return the operations that undo it."""

        if not self.is_paired:
            raise IrreversibleError(f"Migration {self.revision!r} cannot be reversed because it does not use migrate()")
        editor = MigrationEditor(schema.copy())
        self.migrate(editor)
        inverses: list[Operation] = []
        for operation in editor.operations:
            try:
                inverses.append(operation.inverse(schema))
            except IrreversibleError as error:
                raise IrreversibleError(f"Migration {self.revision!r} cannot be reversed: {error}") from error
            operation.apply(schema)
        return inverses[::-1]
