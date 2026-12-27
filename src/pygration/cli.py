"""Command-line interface for migration scaffolding and code generation."""

from __future__ import annotations

import argparse
from pathlib import Path

from pygration.loader import load_migrations, scaffold_migration
from pygration.manager import MigrationManager


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pygration")
    subparsers = parser.add_subparsers(dest="command", required=True)

    new_parser = subparsers.add_parser("new", help="Create a numbered migration stub")
    new_parser.add_argument("name", help="Human-readable migration name")
    new_parser.add_argument("--directory", default="migrations", help="Directory containing migration files")
    new_parser.add_argument("--merge", action="store_true", help="Join all branches of the migration history")

    render_parser = subparsers.add_parser("render", help="Render runtime classes from migrations")
    render_parser.add_argument("--directory", default="migrations", help="Directory containing migration files")
    render_parser.add_argument("--output", required=True, help="File that will receive the generated code")
    render_parser.add_argument("--style", choices=["dataclass", "namedtuple"], default="dataclass")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "new":
        file_path = scaffold_migration(args.directory, args.name, merge=args.merge)
        print(file_path)
        return 0

    migrations = load_migrations(args.directory)
    manager = MigrationManager(migrations)
    output_path = Path(args.output)
    output_path.write_text(manager.render_types(style=args.style), encoding="utf-8")
    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
