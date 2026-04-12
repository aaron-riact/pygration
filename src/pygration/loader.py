"""Filesystem helpers for migration-first workflows."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

from pygration.migration import Migration


MIGRATION_FILE_PATTERN = re.compile(r"^m(?P<number>\d{3})_(?P<name>[a-z0-9_]+)\.py$")


def load_migrations(directory: str | Path) -> list[Migration]:
    """Load migration instances from a directory in revision order."""

    path = Path(directory)
    migrations: list[Migration] = []
    for file_path in sorted(path.iterdir()):
        if not file_path.is_file() or not MIGRATION_FILE_PATTERN.match(file_path.name):
            continue
        module = _load_module(file_path)
        migrations.append(_extract_migration(module, file_path))
    return migrations


def scaffold_migration(directory: str | Path, name: str) -> Path:
    """Create a new numbered migration stub and return its path."""

    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    next_number = _next_migration_number(path)
    slug = _slugify(name)
    file_path = path / f"m{next_number:03d}_{slug}.py"
    file_path.write_text(_render_stub(next_number, slug), encoding="utf-8")
    return file_path


def _next_migration_number(directory: Path) -> int:
    numbers = []
    for file_path in directory.iterdir():
        match = MIGRATION_FILE_PATTERN.match(file_path.name)
        if match:
            numbers.append(int(match.group("number")))
    return (max(numbers) + 1) if numbers else 1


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
