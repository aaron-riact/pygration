from __future__ import annotations

import pytest

from pygration import Migration, MigrationManager, Node, Snapshot, VersionError, load_migrations, scaffold_migration
from pygration.cli import main
from pygration.history import History


def step(revision, parent=None, migrate=lambda m: None) -> Migration:
    cls = type("Step", (Migration,), {"revision": revision, "parent": parent, "migrate": lambda self, m: migrate(m)})
    return cls()


def create_leaf(m):
    m.create_type("Leaf")


def add(name):
    return lambda m: m.add_field("Leaf", name, "str", default=name)


def branched(*, merge=True, left=add("left"), right=add("right")) -> MigrationManager:
    steps = [step("base", migrate=create_leaf), step("left", "base", left), step("right", "base", right)]
    return MigrationManager([*steps, step("merge", ("left", "right"))] if merge else steps)


def leaf(version) -> Snapshot:
    return Snapshot("a", {"a": Node("a", "Leaf")}, version)


def test_migrations_without_parents_follow_each_other():
    history = History([step("a"), step("b"), step("c")])

    assert history.head == "c"
    assert [migration.revision for migration in history.between("a", "c")] == ["b", "c"]


def test_list_order_does_not_matter_when_parents_are_set():
    history = History([step("c", "b"), step("b", "a"), step("a", ())])

    assert [migration.revision for migration in history.through("c")] == ["a", "b", "c"]


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ([step("")], "has no revision name"),
        ([step("a"), step("a")], "More than one migration has the revision name 'a'"),
        ([step("a", "gone")], "'a' has an unknown parent 'gone'"),
        ([step("a", "b"), step("b", "a")], "form a cycle"),
    ],
)
def test_invalid_histories_are_rejected(steps, message):
    with pytest.raises(VersionError, match=message):
        History(steps)


def test_unmerged_branches_have_no_latest_version():
    manager = branched(merge=False)

    with pytest.raises(VersionError, match="more than one latest migration: left, right"):
        manager.schema_at()
    assert list(manager.schema_at("right").types["Leaf"].fields) == ["right"]


@pytest.mark.parametrize("version", [0, "base", "left", "right", "merge"])
def test_every_branch_reaches_the_merge(version):
    manager = branched()
    snapshot = leaf("base") if version == 0 else manager.migrate_snapshot(leaf("base"), to_version=version)
    migrated = manager.migrate_snapshot(snapshot)

    assert migrated.version == "merge"
    assert migrated.nodes["a"].fields == {"left": "left", "right": "right"}


def test_branches_that_conflict_are_rejected():
    def set_default(value):
        return lambda m: m.alter_field("Leaf", "name", default=value)

    manager = MigrationManager([
        step("base", migrate=lambda m: (m.create_type("Leaf"), m.add_field("Leaf", "name", "str", default=""))),
        step("left", "base", set_default("left")),
        step("right", "base", set_default("right")),
        step("merge", ("left", "right")),
    ])

    assert manager.migrate_snapshot(leaf("left")).version == "merge"
    with pytest.raises(VersionError, match="different schemas depending on their order"):
        manager.migrate_snapshot(leaf("right"))


def test_versions_on_separate_branches_do_not_connect():
    with pytest.raises(VersionError, match="'right' does not come after version 'left'"):
        branched().migrate_snapshot(leaf("left"), to_version="right")


def test_numbered_versions_work_only_while_they_have_one_meaning():
    history = branched().history

    assert [history.resolve(number) for number in (0, 1, 4)] == [0, "base", "merge"]
    for number in (2, 3):
        with pytest.raises(VersionError, match="ambiguous"):
            history.resolve(number)
    for number in (-1, 5):
        with pytest.raises(VersionError, match="between 0 and 4"):
            history.resolve(number)
    with pytest.raises(VersionError, match="Unknown revision 'gone'"):
        history.resolve("gone")


def write(directory, *names, parent=None):
    for name in names:
        (directory / name).write_text(
            "from pygration import Migration\n\n"
            "class Migration(Migration):\n"
            f"    parent = {parent!r}\n"
            "    def migrate(self, m):\n"
            "        pass\n",
            encoding="utf-8",
        )


def test_loader_names_and_links_files_by_number(tmp_path):
    write(tmp_path, "m001_a.py", "m002_b.py")

    assert [(m.revision, m.parent) for m in load_migrations(tmp_path)] == [("001_a", ()), ("002_b", "001_a")]


@pytest.mark.parametrize(
    ("names", "message"),
    [
        (["m001_a.py", "m2_b.py"], "Invalid migration file name 'm2_b.py'"),
        (["m001_a.py", "m003_b.py"], "'m003_b.py' has no parent"),
        (["m001_a.py", "m001_b.py"], "'m001_a.py' has no parent"),
        (["m001_a.py", "m002_a.py", "m002_b.py", "m003_c.py"], "'m003_c.py' has no parent"),
    ],
)
def test_loader_rejects_unclear_numbering(tmp_path, names, message):
    write(tmp_path, *names)

    with pytest.raises(ValueError, match=message):
        load_migrations(tmp_path)


def test_loader_reports_two_files_with_the_same_number(tmp_path):
    write(tmp_path, "m001_a.py", "m002_a.py", "m002_b.py")

    with pytest.raises(VersionError, match="002_a, 002_b"):
        MigrationManager(load_migrations(tmp_path)).schema_at()


def test_scaffold_continues_past_three_digits(tmp_path):
    write(tmp_path, "m999_a.py", parent=())

    assert scaffold_migration(tmp_path, "next").name == "m1000_next.py"
    assert scaffold_migration(tmp_path, "after").name == "m1001_after.py"
    assert load_migrations(tmp_path)[-1].parent == "1000_next"


def test_cli_merges_branches(tmp_path):
    scaffold_migration(tmp_path, "start")
    write(tmp_path, "m002_left.py", "m002_right.py", parent="001_start")

    with pytest.raises(VersionError, match="002_left, 002_right"):
        main(["new", "next", "--directory", str(tmp_path)])
    main(["new", "join", "--merge", "--directory", str(tmp_path)])
    main(["new", "next", "--directory", str(tmp_path)])

    history = History(load_migrations(tmp_path))
    assert history.head == "004_next"
    assert [migration.revision for migration in history.through("004_next")] == [
        "001_start", "002_left", "002_right", "003_join", "004_next",
    ]
    with pytest.raises(VersionError, match="no branches to merge"):
        scaffold_migration(tmp_path, "again", merge=True)
