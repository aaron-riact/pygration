import os, sys, importlib.util, yaml

MIGRATIONS_DIR = "migrations"
GENERATED_FILE = "generated_types.py"

# Initial V0 State
REGISTRY = {
    "Leaf": {"fields": [("name", "str")]},
    "Branch": {"fields": [("name", "str"), ("children", "List[Any]")]}
}

def get_migrations():
    """Dynamically loads and returns all migration classes in order."""
    files = sorted([f for f in os.listdir(MIGRATIONS_DIR) if f.startswith('m') and f.endswith('.py')])
    migration_instances = []
    for f in files:
        spec = importlib.util.spec_from_file_location(f[:-3], os.path.join(MIGRATIONS_DIR, f))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        migration_instances.append(mod.Migration())
    return migration_instances

def generate_code():
    """Updates generated_types.py based on the migration history."""
    m_chain = get_migrations()
    registry = REGISTRY.copy()
    for m in m_chain:
        m.migrate_schema(registry)

    content = ["from typing import NamedTuple, List, Any\n"]
    for name, config in registry.items():
        content.append(f"class {name}(NamedTuple):")
        for field, ftype in config["fields"]:
            content.append(f"    {field}: {ftype}")
        content.append("\n")
    
    with open(GENERATED_FILE, "w") as f:
        f.write("\n".join(content))
    print(f"✅ Generated {len(m_chain)} migrations into {GENERATED_FILE}")

def show_status(path):
    with open(path) as f:
        data = yaml.safe_load(f)
    ver = data.get("version", 0)
    m_chain = get_migrations()
    print(f"Status for {path}: (Version {ver})")
    for i, m in enumerate(m_chain):
        print(f"  [{'X' if i < ver else ' '}] {m.__class__.__module__}")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "migrate":
        generate_code()
    elif cmd == "status":
        show_status(sys.argv[2])
    elif cmd == "new":
        # logic to write the boilerplate m00X_name.py from previous turns
        pass

