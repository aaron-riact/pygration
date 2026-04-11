import yaml
import generated_types
from manager import get_migrations

def reify(data):
    """Automatically turns dicts into NamedTuples using introspection."""
    cls_name = data.get("type")
    if not cls_name: return data
    cls = getattr(generated_types, cls_name)
    
    # Process children first
    if "children" in data:
        data["children"] = [reify(c) for c in data["children"]]
    
    # Only pass fields that actually exist in the NamedTuple
    valid_data = {k: v for k, v in data.items() if k in cls._fields}
    return cls(**valid_data)

def load_scene(path):
    with open(path) as f:
        data = yaml.safe_load(f)
    
    v_start = data.get("version", 0)
    m_chain = get_migrations()
    
    # Apply all missing data migrations
    for i in range(v_start, len(m_chain)):
        data = m_chain[i].migrate_data(data)
    
    data["version"] = len(m_chain) # Bring up to date
    return reify(data)

