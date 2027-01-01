"""Fails when money code works in anything but whole cents: no float, no true division."""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MONEY = ["saltmarsh/fares.py", "saltmarsh/passes.py"]

problems = []
for name in MONEY:
    tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            problems.append(f"{name}:{node.lineno}: a float, {node.value}; amounts are whole cents")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            problems.append(f"{name}:{node.lineno}: true division gives a float; use // on cents")
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("float", "round"):
            problems.append(f"{name}:{node.lineno}: {node.func.id}() on an amount; amounts are whole cents")
if problems:
    sys.exit("\n".join(problems))
print(f"units: {len(MONEY)} money modules work in whole cents")
