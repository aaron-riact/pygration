from pygration import Migration, SchemaEditor, Snapshot


class Migration(Migration):
    revision = "002"
    description = "add leaf colors"

    def apply(self, editor: SchemaEditor) -> None:
        editor.add_field("Leaf", "color", "str", default="white")

    def migrate_snapshot(self, snapshot: Snapshot) -> Snapshot:
        migrated = snapshot.copy()
        for node in migrated.walk():
            if node.type_name == "Leaf":
                node.fields.setdefault("color", "legacy-red")
        return migrated
