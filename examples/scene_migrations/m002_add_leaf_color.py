from pygration import Migration, MigrationEditor, Node


def mark_as_legacy(leaf: Node) -> None:
    leaf.fields["color"] = "legacy-red"


class Migration(Migration):
    revision = "002"
    description = "add leaf colors"

    def migrate(self, m: MigrationEditor) -> None:
        m.add_field("Leaf", "color", "str", default="white")
        m.map_nodes("Leaf", mark_as_legacy)
