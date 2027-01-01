"""Loads records and checks them against the fields written from the schema."""

from saltmarsh.gen.fields import FIELDS

TYPES = {"string": str, "integer": int, "boolean": bool}


def load(kind, data):
    """A record of one kind: every required field present, every field of its type."""
    fields = FIELDS[kind]
    record = {}
    for name, spec in fields.items():
        if name not in data:
            if spec["required"]:
                raise ValueError(f"{kind} needs {name}")
            continue
        if not isinstance(data[name], TYPES[spec["type"]]):
            raise ValueError(f"{kind}.{name} must be {spec['type']}")
        record[name] = data[name]
    unknown = sorted(set(data) - set(fields))
    if unknown:
        raise ValueError(f"{kind} has no field {unknown[0]}")
    return record
