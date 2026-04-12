"""Migration base classes."""

from __future__ import annotations

from abc import ABC, abstractmethod

from pygration.model import Snapshot
from pygration.schema import SchemaEditor


class Migration(ABC):
    """Base class for migration definitions.

    Each migration may mutate the generated schema, the normalized snapshot, or
    both. The schema mutation defines the target runtime shape for this revision.
    The snapshot migration brings already-deserialized instances forward so they
    match that shape.
    """

    revision: str = ""
    description: str = ""

    @abstractmethod
    def apply(self, editor: SchemaEditor) -> None:
        """Mutate the schema to describe this revision step."""

    def migrate_snapshot(self, snapshot: Snapshot) -> Snapshot:
        """Transform normalized object data for this revision.

        The default behavior is intentionally a no-op because not every schema
        change requires a data rewrite.
        """

        return snapshot