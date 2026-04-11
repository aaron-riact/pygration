import pytest
import yaml
from loader import load_scene, reify

def test_v0_to_latest_migration(tmp_path):
    """
    Test that a scene without a version number gets migrated 
    through all steps (m001, m002) and correctly reified.
    """
    # 1. Create a "Legacy" v0 YAML file (no version, no 'color', no 'id')
    legacy_data = {
        "type": "Branch",
        "name": "Root",
        "children": [
            {"type": "Leaf", "name": "Child_A"}
        ]
    }
    
    scene_file = tmp_path / "legacy_scene.yaml"
    with open(scene_file, "w") as f:
        yaml.dump(legacy_data, f)

    # 2. Run the loader (which triggers the migration chain)
    root = load_scene(str(scene_file))

    # 3. Assertions: Check if structural changes were applied
    assert root.id == 5, "Branch should have been assigned a default ID in m002"
    
    leaf = root.children[0]
    assert leaf.name == "Child_A"
    assert leaf.color == "red", "Leaf should have migrated 'color' in m001"
    assert leaf.z_index == 1, "Leaf should have migrated 'id' in m002"
    
    # 4. Assertions: Check if the type is correct (Immutable NamedTuple)
    from generated_types import Branch, Leaf
    assert isinstance(root, Branch)
    assert isinstance(leaf, Leaf)

def test_idempotency(tmp_path):
    """Ensure running migrations on an already up-to-date file does nothing."""
    latest_data = {
        "version": 2, # Already at latest
        "type": "Leaf",
        "name": "Static",
        "color": "blue",
        "id": 5
    }
    
    scene_file = tmp_path / "latest_scene.yaml"
    with open(scene_file, "w") as f:
        yaml.dump(latest_data, f)

    # Loader should skip migration loops
    node = load_scene(str(scene_file))
    assert node.color == "blue" # Should not be overwritten by migration defaults
    assert node.id == 5

