"""The first run after an install. Intent: someone with only Claude Code can install the plugin and run it, so
the launcher brings its own uv, Python libraries and grammars; it says so when one cannot be had, and the next
run tries again. A uv written here stands in for the real one: it lays out a .venv whose python notes how it
was called."""

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tests.cdp import ROOT

UV = """#!/bin/sh
echo "uv $1" >> "$CALLS"
[ "$1" = sync ] || exit 0
[ ! -e "$OFFLINE" ] || { echo "error: could not reach pypi.org" >&2; exit 2; }
mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"
cat > "$UV_PROJECT_ENVIRONMENT/bin/python" <<'PYTHON'
#!/bin/sh
shift
echo "explain.py $1" >> "$CALLS"
[ "$1" != setup ] || mkdir -p "$EXPLAIN_THIS_HOME/grammars"
PYTHON
chmod +x "$UV_PROJECT_ENVIRONMENT/bin/python"
"""
TOOLS = ("sh", "dirname", "uname", "sed", "awk", "mkdir", "mktemp", "curl", "mv", "rm", "cat", "chmod")
# The tar of Linux runs gzip as a program of its own; the one of macOS does not.
UNPACK = ("tar", "gzip")


@dataclass
class Installed:
    """The plugin as Claude Code leaves it: a copy, with a PATH that has the usual tools and no uv."""

    home: Path
    programs: Path
    variables: dict[str, str] = field(default_factory=dict[str, str])

    @property
    def plugin(self) -> Path:
        return self.home / "plugin"

    def offline(self, yes: bool) -> None:
        (self.home / "offline").touch() if yes else (self.home / "offline").unlink()

    def run(self) -> tuple[int, list[str], str]:
        """Runs `explain-this map`. Gives the exit code, what it called and what it said."""
        calls = self.home / "calls"
        calls.write_text("")
        variables = {
            "PATH": str(self.programs),
            "HOME": str(self.home),
            "EXPLAIN_THIS_HOME": str(self.home / "data"),
            "EXPLAIN_THIS_GRAMMARS": str(self.home / "data" / "grammars"),
            "CALLS": str(calls),
            "OFFLINE": str(self.home / "offline"),
            **self.variables,
        }
        command = [str(self.plugin / "bin" / "explain-this"), "map"]
        done = subprocess.run(command, env=variables, capture_output=True, text=True, check=False)
        return done.returncode, calls.read_text().splitlines(), done.stderr


@pytest.fixture
def installed(tmp_path: Path) -> Installed:
    plugin = tmp_path / "plugin"
    shutil.copytree(ROOT / "bin", plugin / "bin")
    programs = tmp_path / "programs"
    programs.mkdir()
    for tool in (*TOOLS, *UNPACK, "sha256sum" if shutil.which("sha256sum") else "shasum"):
        found = shutil.which(tool)
        assert found, tool
        (programs / tool).symlink_to(found)
    return Installed(tmp_path, programs)


def with_uv(installed: Installed) -> None:
    (installed.programs / "uv").write_text(UV)
    (installed.programs / "uv").chmod(0o755)


def published(installed: Installed, named: bytes | None = None) -> None:
    """A host that has this uv for every platform. The plugin names it, or `named` in its place."""
    lines = (installed.plugin / "bin" / "uv.pin").read_text().splitlines()
    version, builds = lines[0], [line.split()[1] for line in lines[1:]]
    pins = [version]
    for build in builds:
        archive = installed.home / "host" / version / f"{build}.tar.gz"
        archive.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive, "w:gz") as tar:
            member = tarfile.TarInfo(f"{build}/uv")
            member.size, member.mode = len(UV), 0o755
            tar.addfile(member, io.BytesIO(UV.encode()))
        pins.append(f"{hashlib.sha256(named or archive.read_bytes()).hexdigest()}  {build}")
    (installed.plugin / "bin" / "uv.pin").write_text("\n".join(pins) + "\n")
    installed.variables["EXPLAIN_THIS_UV_BASE"] = (installed.home / "host").as_uri()


def test_only_the_first_run_sets_the_plugin_up(installed: Installed) -> None:
    with_uv(installed)
    code, calls, said = installed.run()
    assert code == 0 and calls == ["uv sync", "explain.py setup", "explain.py map"]
    assert "downloading what it needs" in said
    assert installed.run() == (0, ["explain.py map"], "")


def test_a_set_up_that_failed_says_why_and_is_tried_again(installed: Installed) -> None:
    with_uv(installed)
    installed.offline(True)
    code, calls, said = installed.run()
    assert code == 1 and "explain.py map" not in calls
    assert "could not reach pypi.org" in said and "could not install its Python libraries" in said
    installed.offline(False)
    assert installed.run()[1] == ["uv sync", "explain.py setup", "explain.py map"]


def test_without_uv_it_uses_the_one_the_plugin_names(installed: Installed) -> None:
    published(installed)
    assert installed.run()[:2] == (0, ["uv sync", "explain.py setup", "explain.py map"])
    kept = [p for p in (installed.home / "data" / "uv").rglob("*") if p.is_file()]
    assert [p.name for p in kept] == ["uv"] and os.access(kept[0], os.X_OK)


def test_a_uv_that_is_not_the_one_named_is_never_run(installed: Installed) -> None:
    published(installed, named=b"another build")
    code, calls, said = installed.run()
    assert (code, calls) == (1, []) and "nothing was installed" in said
    assert not [p for p in (installed.home / "data").rglob("*") if p.is_file()]
