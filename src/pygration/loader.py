"""Filesystem helpers for migration-first workflows."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

from pygration.migration import Migration


MIGRATION_FILE_PATTERN = re.compile(r"^m(?P<number>\d{3,})_(?P<name>[a-z0-9_]+)\.py$")
MIGRATION_LIKE_PATTERN = re.compile(r"^m\d.*\.py$")


def load_migrations(directory: str | Path) -> list[Migration]:
    """Load migration instances from a directory in revision order.

    Raises ``ValueError`` if the files are not numbered 1, 2, 3, ... exactly
    once each. A snapshot version is a position in this list, so a skipped or
    duplicated number would make old snapshots miss a migration.
    """

    return [_extract_migration(_load_module(file_path), file_path) for file_path in _migration_files(Path(directory))]


def scaffold_migration(directory: str | Path, name: str) -> Path:
    """Create a new numbered migration stub and return its path."""

    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    next_number = len(_migration_files(path)) + 1
    slug = _slugify(name)
    file_path = path / f"m{next_number:03d}_{slug}.py"
    file_path.write_text(_render_stub(next_number, slug), encoding="utf-8")
    return file_path


def _migration_files(directory: Path) -> list[Path]:
    """Return the migration files in number order, checking names and numbering."""

    numbered: list[tuple[int, Path]] = []
    for file_path in sorted(directory.iterdir()):
        if not file_path.is_file():
            continue
        match = MIGRATION_FILE_PATTERN.match(file_path.name)
        if match:
            numbered.append((int(match.group("number")), file_path))
        elif MIGRATION_LIKE_PATTERN.match(file_path.name):
            raise ValueError(f"Invalid migration file name {file_path.name!r}, expected a name like 'm001_add_color.py'")

    numbered.sort()
    for expected, (number, file_path) in enumerate(numbered, start=1):
        if number != expected:
            raise ValueError(f"Expected migration number {expected:03d}, found {file_path.name!r}")
    return [file_path for _, file_path in numbered]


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


def _render_stub(number: int, slug: str) -> str:
    revision = f"{number:03d}"
    title = slug.replace("_", " ")
    return f'''from pygration import Migration, SchemaEditor, Snapshot


class Migration(Migration):
    revision = "{revision}"
    description = "{title}"

    def apply(self, editor: SchemaEditor) -> None:
        """Mutate the generated schema for this revision."""

    def migrate_snapshot(self, snapshot: Snapshot) -> Snapshot:
        """Upgrade normalized object data for this revision."""

        return snapshot
'''
