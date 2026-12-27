import json
import os
from collections.abc import Mapping


def write_summary(markdown: str) -> None:
    path = os.environ.get("RUMBA_REPORT_MARKDOWN") or os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as summary:
            summary.write(markdown + "\n")


def write_costs(costs: Mapping[str, float]) -> None:
    path = os.environ.get("RUMBA_REPORT_JSON")
    if path:
        with open(path, "w", encoding="utf-8") as report:
            json.dump(dict(costs), report, indent=2)
