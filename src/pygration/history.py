"""Migration history as a graph of named revisions."""

from __future__ import annotations

from collections.abc import Sequence

from pygration.migration import Migration
from pygration.model import Version
from pygration.ordering import CycleError, parents_first


class VersionError(ValueError):
    """Raised when a version or the migration history is invalid."""


class History:
    """Migrations ordered so that every parent comes before its children.

    A version is the name of a revision. It stands for that migration and all
    of its ancestors. ``0`` is the state before the first migration.
    """

    def __init__(self, migrations: Sequence[Migration]):
        self._by_revision: dict[str, Migration] = {}
        self._parents: dict[str, tuple[str, ...]] = {}
        previous: tuple[str, ...] = ()
        for migration in migrations:
            revision = migration.revision
            if not revision:
                raise VersionError(f"{type(migration).__qualname__} has no revision name")
            if revision in self._by_revision:
                raise VersionError(f"More than one migration has the revision name {revision!r}")
            parent = migration.parent
            self._by_revision[revision] = migration
            self._parents[revision] = previous if parent is None else (parent,) if isinstance(parent, str) else tuple(parent)
            previous = (revision,)

        for revision, parents in self._parents.items():
            for parent in parents:
                if parent not in self._parents:
                    raise VersionError(f"Migration {revision!r} has an unknown parent {parent!r}")
        try:
            self._order = parents_first(self._parents, self._parents.__getitem__)
        except CycleError as error:
            raise VersionError(f"Migration parents form a cycle: {error}") from error

    @property
    def heads(self) -> list[str]:
        """Return the revisions that are not the parent of another one."""

        used = {parent for parents in self._parents.values() for parent in parents}
        return [revision for revision in self._order if revision not in used]

    @property
    def head(self) -> Version:
        """Return the latest revision, or raise if the history has unmerged branches."""

        heads = self.heads
        if len(heads) > 1:
            raise VersionError(
                f"The history has more than one latest migration: {', '.join(heads)}. "
                "Create a merge migration that has all of them as parents"
            )
        return heads[0] if heads else 0

    def resolve(self, version: Version | None) -> Version:
        """Return the revision name for a version. ``None`` means the latest.

        Snapshots from before revision names store a number, the count of
        applied migrations. It is accepted while it has only one meaning.
        """

        if version is None:
            return self.head
        if isinstance(version, str):
            if version not in self._by_revision:
                raise VersionError(f"Unknown revision {version!r}")
            return version
        if not 0 <= version <= len(self._order):
            raise VersionError(f"Version must be between 0 and {len(self._order)}, got {version}")
        if version == 0:
            return 0
        revision = self._order[version - 1]
        is_only_path = self._closure(revision) == set(self._order[:version]) and all(
            revision in self._closure(later) for later in self._order[version:]
        )
        if not is_only_path:
            raise VersionError(f"Version {version} is ambiguous because the history has branches. Use a revision name")
        return revision

    def through(self, version: Version) -> list[Migration]:
        """Return every migration that a resolved version includes, in order."""

        included = self._closure(version)
        return [self._by_revision[revision] for revision in self._order if revision in included]

    def between(self, start: Version, target: Version) -> list[Migration]:
        """Return the migrations that lead from one resolved version to a later one."""

        applied, wanted = self._closure(start), self._closure(target)
        if not applied <= wanted:
            raise VersionError(f"Version {target!r} does not come after version {start!r}")
        return [self._by_revision[revision] for revision in self._order if revision in wanted - applied]

    def _closure(self, version: Version) -> set[str]:
        found: set[str] = set()
        pending = [version] if isinstance(version, str) else []
        while pending:
            revision = pending.pop()
            if revision not in found:
                found.add(revision)
                pending.extend(self._parents[revision])
        return found
