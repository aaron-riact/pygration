from abc import ABC, abstractmethod

class ScenegraphMigration(ABC):
    @abstractmethod
    def migrate_schema(self, registry: dict):
        """Mutate the 'registry' dict which defines the NamedTuple fields."""
        pass

    @abstractmethod
    def migrate_data(self, data: dict) -> dict:
        """Recursively mutate the raw dictionary loaded from YAML."""
        pass

