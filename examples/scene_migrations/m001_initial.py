from pygration import Migration, MigrationEditor


class Migration(Migration):
    revision = "001"
    description = "create initial scene types"

    def migrate(self, m: MigrationEditor) -> None:
        m.create_type("Leaf")
        m.add_field("Leaf", "name", "str")
        m.create_type("Branch")
        m.add_field("Branch", "name", "str")
        m.add_field("Branch", "children", "list[Branch | Leaf]", default=[])
