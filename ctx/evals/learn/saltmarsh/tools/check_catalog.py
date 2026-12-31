"""Fails when the notice catalogs do not hold the same keys and the same values to fill in."""

import json
import re
import sys
from pathlib import Path

CATALOGS = Path(__file__).resolve().parent.parent / "saltmarsh" / "messages"


def shape(file):
    notices = json.loads(file.read_text(encoding="utf-8"))
    return {key: sorted(set(re.findall(r"{(\w+)}", text))) for key, text in notices.items()}


shapes = {file.stem: shape(file) for file in sorted(CATALOGS.glob("*.json"))}
english = shapes["en"]
problems = []
for language, own in shapes.items():
    for key in sorted(set(english) - set(own)):
        problems.append(f"{language}.json has no notice {key}")
    for key in sorted(set(own) - set(english)):
        problems.append(f"{language}.json has a notice en.json lacks: {key}")
    for key in sorted(set(own) & set(english)):
        if own[key] != english[key]:
            problems.append(f"{language}.json fills in other values than en.json for {key}")
if problems:
    sys.exit("\n".join(problems))
print(f"catalog: {len(shapes)} languages hold the same {len(english)} notices")
