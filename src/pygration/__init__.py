"""Public package surface for pygration."""

from pygration.adapters import CallbackAdapter
from pygration.codegen import build_types, render_module
from pygration.history import VersionError
from pygration.loader import load_migrations, scaffold_migration
from pygration.manager import MigrationManager
from pygration.migration import Migration
from pygration.model import Node, Reference, Snapshot
from pygration.operations import IrreversibleError
from pygration.schema import MISSING, FieldSpec, MigrationEditor, Schema, SchemaEditor, SchemaError, TypeSpec
from pygration.validation import ValidationError

__all__ = [
	"CallbackAdapter",
	"FieldSpec",
	"IrreversibleError",
	"MISSING",
	"Migration",
	"MigrationEditor",
	"MigrationManager",
	"Node",
	"Reference",
	"Schema",
	"SchemaEditor",
	"SchemaError",
	"Snapshot",
	"TypeSpec",
	"ValidationError",
	"VersionError",
	"__version__",
	"build_types",
	"load_migrations",
	"render_module",
	"scaffold_migration",
]

__version__ = "0.1.0"
