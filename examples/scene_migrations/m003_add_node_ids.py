from pygration import Migration, MigrationEditor, Snapshot


def number_nodes(snapshot: Snapshot) -> None:
    for index, node in enumerate(snapshot.walk(), start=1):
        node.fields["node_id"] = index


class Migration(Migration):
    revision = "003"
    description = "add node ids"

    def migrate(self, m: MigrationEditor) -> None:
        m.add_field("Leaf", "node_id", "int", default=0)
        m.add_field("Branch", "node_id", "int", default=0)
        m.map_snapshot(number_nodes)
