from typing import NamedTuple, List, Any

def get_types_for_version(version_limit: int):
    """Replays schema mutations up to a specific version and returns classes."""
    registry = {
        "Leaf": {"fields": [("name", str)]},
        "Branch": {"fields": [("name", str), ("children", List[Any])]}
    }
    
    # Only apply migrations up to the file's version
    m_chain = get_all_migration_instances()
    for i in range(version_limit):
        m_chain[i].migrate_schema(registry)
        
    # Create the classes dynamically
    return {
        name: NamedTuple(name, config["fields"]) 
        for name, config in registry.items()
    }

def load_legacy_scene(path):
    # 1. Peek at version
    with open(path) as f:
        raw_data = yaml.safe_load(f)
    v = raw_data.get("version", 0)

    # 2. Get the "Ghost Classes" for that era
    LegacyNodes = get_types_for_version(v)

    # 3. Reify into those specific old classes
    # (Using a version-aware reifier)
    old_tree = reify_with_classes(raw_data, LegacyNodes)

    # 4. Pass the REAL objects to the migration
    m_chain = get_all_migration_instances()
    current_tree = old_tree
    
    for i in range(v, len(m_chain)):
        # Now migrate_data can work with objects!
        current_tree = m_chain[i].migrate_objects(current_tree)
        
    return current_tree

