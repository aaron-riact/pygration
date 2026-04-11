from base import ScenegraphMigration

class Migration(ScenegraphMigration):
    def migrate_schema(self, registry):
        registry["Leaf"]["fields"].append(("color", "str = 'white'"))

    def migrate_data(self, data):
        if data.get("type") == "Leaf":
            data.setdefault("color", "white")
        if "children" in data:
            for c in data["children"]: self.migrate_data(c)
        return data

