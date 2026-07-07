"""Demonstrates the renderer pattern enabled by FieldSpec/TypeSpec's opaque
args/kwargs passthrough (see schema.py). A builder callback is registered
once per renderer invocation, not per field -- migrations end up looking
like a near-direct transcription of whatever real target API they drive
(here, a stand-in for riact_common's make_property + a RiStore-like class
registry), and a field whose annotation names another declared type is
resolved as a nested reference instead of a plain property, with no special
support needed from pygration itself.
"""
from dataclasses import dataclass

from pygration.schema import MISSING, Schema, SchemaEditor


# --- Stand-ins for a real target system (riact_common.property + RiStore's
# ClassView/PropertyView), defined entirely outside pygration -----------------

@dataclass
class Property:
    value: object
    constraints: tuple
    label: str | None = None
    description: str | None = None


class BuiltClass:
    def __init__(self, name, base, properties):
        self.name = name
        self.base = base
        self.properties = properties


def make_property(value, *constraints, label=None, description=None):
    return Property(value, constraints, label, description)


def build_registry(schema: Schema) -> dict[str, BuiltClass]:
    """The renderer: set up once, reused for every type/field in the schema."""

    built: dict[str, BuiltClass] = {}

    def build_type(type_name: str) -> BuiltClass:
        if type_name in built:
            return built[type_name]
        type_spec = schema.types[type_name]
        properties = {}
        for field_name, field in schema.effective_fields(type_name).items():
            if field.annotation in schema.types:
                properties[field_name] = build_type(field.annotation)
            else:
                default = None if field.default is MISSING else field.default
                properties[field_name] = make_property(default, *field.args, **field.kwargs)
        result = BuiltClass(type_name, type_spec.base, properties)
        built[type_name] = result
        return result

    for type_name in schema.types:
        build_type(type_name)
    return built


def test_renderer_consumes_passthrough_like_a_real_make_property_call():
    schema = Schema()
    editor = SchemaEditor(schema)

    editor.create_type("DeviceSettingsForWorkholding")
    editor.add_field(
        "DeviceSettingsForWorkholding", "workholding_id", str, default="",
        label="Workholding ID", description="Workholding identifier",
    )

    editor.create_type("Workholding")
    editor.add_field("Workholding", "device_settings", "DeviceSettingsForWorkholding")

    editor.create_type("ManualWorkholding", base="Workholding", label="Manual Workholding")
    editor.add_field(
        "ManualWorkholding", "max_torque", float, "Typed(float)", "Range(0.0, 100000.0)",
        default=40.0, label="Max Torque [Nm]",
        description="The maximal torque that the workholding can take.",
    )

    built = build_registry(schema)
    manual = built["ManualWorkholding"]

    # Inherited field, resolved as a nested type reference (no annotation on
    # pygration's side needed to recognize this -- the renderer just checks
    # whether the annotation names a type already in the schema).
    device_settings = manual.properties["device_settings"]
    assert isinstance(device_settings, BuiltClass)
    assert device_settings.properties["workholding_id"].value == ""
    assert device_settings.properties["workholding_id"].label == "Workholding ID"

    # Own field: opaque args/kwargs forwarded verbatim into make_property,
    # a near-mechanical transcription of the real MockUpData call this
    # mirrors: make_property(40.0, Typed(float), Range(0.0, 100000.0),
    #                         label="Max Torque [Nm]", description="...").
    max_torque = manual.properties["max_torque"]
    assert max_torque.value == 40.0
    assert max_torque.constraints == ("Typed(float)", "Range(0.0, 100000.0)")
    assert max_torque.label == "Max Torque [Nm]"
    assert max_torque.description == "The maximal torque that the workholding can take."
