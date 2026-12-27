"""Run every numbered example that takes no argument, in order."""

import subprocess
import sys
from pathlib import Path

NEEDS_ARGUMENT = {"11_working_directory.py"}

for script in sorted(Path(__file__).parent.glob("[0-9][0-9]_*.py")):
    if script.name not in NEEDS_ARGUMENT:
        print(f"== {script.name}", flush=True)
        subprocess.run([sys.executable, script], check=True)
