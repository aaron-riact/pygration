"""Filesystem helpers for migration-first workflows."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

from pygration.history import History, VersionError
from pygration.migration import Migration


MIGRATION_FILE_PATTERN = re.compile(r"^m(?P<number>\d{3,})_(?P<name>[a-z0-9_]+)\.py$")
MIGRATION_LIKE_PATTERN = re.compile(r"^m\d.*\.py$")


def load_migrations(directory: str | Path) -> list[Migration]:
    """Load migration instances from a directory in number order.

    A migration without a ``revision`` is named after its file. A migration
    without a ``parent`` follows the file with the previous number, so a gap or
    a duplicate there raises ``ValueError``.
    """

    numbered = [(number, path, _extract_migration(_load_module(path), path)) for number, path in _migration_files(Path(directory))]
    for _, path, migration in numbered:
        migration.revision = migration.revision or path.stem.removeprefix("m")
    for number, path, migration in numbered:
        if migration.parent is None:
            migration.parent = _previous_revision(number, path, numbered)
    return [migration for _, _, migration in numbered]


def scaffold_migration(directory: str | Path, name: str, *, merge: bool = False) -> Path:
    """Create a new numbered migration stub and return its path.

    With ``merge``, the stub joins all branches of the history.
    """

    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    history = History(load_migrations(path))
    parents = tuple(history.heads) if merge else (history.head,) if history.head else ()
    if merge and len(parents) < 2:
        raise VersionError("There are no branches to merge")
    number = max((number for number, _ in _migration_files(path)), default=0) + 1
    slug = _slugify(name)
    file_path = path / f"m{number:03d}_{slug}.py"
    file_path.write_text(_render_stub(f"{number:03d}_{slug}", parents, slug), encoding="utf-8")
    return file_path


def _migration_files(directory: Path) -> list[tuple[int, Path]]:
    """Return the numbered migration files in order, checking their names."""

    numbered: list[tuple[int, Path]] = []
    for file_path in directory.iterdir():
        if not file_path.is_file():
            continue
        match = MIGRATION_FILE_PATTERN.match(file_path.name)
        if match:
            numbered.append((int(match.group("number")), file_path))
        elif MIGRATION_LIKE_PATTERN.match(file_path.name):
            raise ValueError(f"Invalid migration file name {file_path.name!r}, expected a name like 'm001_add_color.py'")
    return sorted(numbered)


def _previous_revision(number: int, path: Path, numbered: list[tuple[int, Path, Migration]]) -> str | tuple[str, ...]:
    if number == 1 and sum(other == 1 for other, _, _ in numbered) == 1:
        return ()
    previous = [migration.revision for other, _, migration in numbered if other == number - 1]
    if len(previous) != 1:
        raise ValueError(
            f"Migration file {path.name!r} has no parent, and there is not exactly one file before it. "
            "Set its parent to the revision it follows"
        )
    return previous[0]


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return slug or "migration"


def _load_module(file_path: Path) -> ModuleType:
    module_name = f"pygration_user_migration_{file_path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load migration module from {file_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _extract_migration(module: ModuleType, file_path: Path) -> Migration:
    if hasattr(module, "migration") and isinstance(module.migration, Migration):
        return module.migration
    candidate = getattr(module, "Migration", None)
    if isinstance(candidate, type) and issubclass(candidate, Migration):
        return candidate()
    if isinstance(candidate, Migration):
        return candidate
    raise TypeError(f"Migration file {file_path} does not expose a valid migration")


def _render_stub(revision: str, parents: tuple[str, ...], slug: str) -> str:
    parent = parents[0] if len(parents) == 1 else parents
    return f'''from pygration import Migration, MigrationEditor


class Migration(Migration):
    revision = "{revision}"
    parent = {parent!r}
    description = "{slug.replace("_", " ")}"

    def migrate(self, m: MigrationEditor) -> None:
        """Change the schema and the data for this revision."""
'''
