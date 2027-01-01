"""Writes saltmarsh/gen/fields.py from the files in saltmarsh/schema."""

import json
import pprint
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / "saltmarsh" / "schema"
OUT = ROOT / "saltmarsh" / "gen" / "fields.py"


def render():
    fields = {}
    for file in sorted(SCHEMA.glob("*.json")):
        spec = json.loads(file.read_text(encoding="utf-8"))
        fields[spec["kind"]] = spec["fields"]
    body = pprint.pformat(fields, width=100, sort_dicts=True)
    return f'"""Written by tools/gen_fields.py from saltmarsh/schema. Do not edit."""\n\nFIELDS = {body}\n'


if __name__ == "__main__":
    OUT.write_text(render(), encoding="utf-8")
