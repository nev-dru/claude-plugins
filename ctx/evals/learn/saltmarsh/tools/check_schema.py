"""Fails when saltmarsh/gen/fields.py is not what the schema files give."""

import sys

from gen_fields import OUT, render

if OUT.read_text(encoding="utf-8") != render():
    sys.exit("saltmarsh/gen/fields.py is out of date with saltmarsh/schema: run make gen")
print("schema: generated fields are up to date")
