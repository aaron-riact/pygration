from pygration import Migration, SchemaEditor, Snapshot


class Migration(Migration):
    revision = "003"
    description = "add node ids"

    def apply(self, editor: SchemaEditor) -> None:
        editor.add_field("Leaf", "node_id", "int", default=0)
        editor.add_field("Branch", "node_id", "int", default=0)

    def migrate_snapshot(self, snapshot: Snapshot) -> Snapshot:
        migrated = snapshot.copy()
        for index, node in enumerate(migrated.walk(), start=1):
            node.fields.setdefault("node_id", index)
        return migrated
