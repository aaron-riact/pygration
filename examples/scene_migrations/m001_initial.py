from pygration import Migration, SchemaEditor


class Migration(Migration):
    revision = "001"
    description = "create initial scene types"

    def apply(self, editor: SchemaEditor) -> None:
        editor.create_type("Leaf")
        editor.add_field("Leaf", "name", "str")
        editor.create_type("Branch")
        editor.add_field("Branch", "name", "str")
        editor.add_field("Branch", "children", "list[Branch | Leaf]", default=[])
