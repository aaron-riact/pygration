from __future__ import annotations

from pathlib import Path

from pygration.cli import main


def test_cli_new_creates_a_numbered_migration(tmp_path):
    result = main(["new", "create scene", "--directory", str(tmp_path)])

    assert result == 0
    assert (tmp_path / "m001_create_scene.py").exists()


def test_cli_render_writes_generated_output(tmp_path):
    migration_dir = tmp_path / "migrations"
    migration_dir.mkdir()
    (migration_dir / "m001_initial.py").write_text(
        "from pygration import Migration, SchemaEditor\n\n"
        "class Migration(Migration):\n"
        "    revision = '001'\n"
        "    description = 'initial'\n\n"
        "    def apply(self, editor: SchemaEditor) -> None:\n"
        "        editor.create_type('Leaf')\n"
        "        editor.add_field('Leaf', 'name', 'str')\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "generated_types.py"

    result = main([
        "render",
        "--directory",
        str(migration_dir),
        "--output",
        str(output_path),
        "--style",
        "namedtuple",
    ])

    assert result == 0
    assert "class Leaf(NamedTuple):" in output_path.read_text(encoding="utf-8")
