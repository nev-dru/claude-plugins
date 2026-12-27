"""A scratch wiki for the tests, driven through the program's own command line."""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
sys.path += map(str, (HERE.parent / "lib/vendor").glob("*.whl"))
FILES = HERE / "files"
READS_PDF = sys.version_info >= (3, 11)

from project_wiki.__main__ import main  # noqa: E402
from project_wiki.pages import properties  # noqa: E402
from project_wiki.wiki import Wiki  # noqa: E402


def run(*args, stdin: str = "") -> tuple[int, str]:
    """The exit status and everything the command printed."""
    out = io.StringIO()
    with mock.patch.object(sys, "argv", ["project-wiki", *map(str, args)]), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = main()
    return status, out.getvalue()


class WikiTest(unittest.TestCase):
    @contextlib.contextmanager
    def stopped_before(self, page: str):
        """The user stops the program just before it writes this file."""
        write = Wiki.add.__globals__["write"]

        def stopping(path, text):
            if path.name == page:
                raise KeyboardInterrupt
            write(path, text)

        with mock.patch.dict(Wiki.add.__globals__, {"write": stopping}), self.assertRaises(KeyboardInterrupt):
            yield

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name).resolve()
        self.root = self.scratch / "wikis"
        self.project = self.start("pickup-lockers", "Pickup lockers", "Lockers at two library branches")

    def start(self, name: str, title: str, about: str) -> Path:
        status, said = run("new", self.root, name, "--title", title, "--about", about)
        self.assertEqual(status, 0, said)
        return self.root / name

    def add(self, *files, origin: str = "confluence", **options) -> str:
        """Save files that must be accepted. A name alone is one of tests/files."""
        flags = [part for name, value in options.items() for part in (f"--{name.replace('_', '-')}", value)]
        status, said = run("add", self.project, *(FILES / f for f in files), "--origin", origin, *flags)
        self.assertEqual(status, 0, said)
        return said

    def pieces(self, doc: str, version: int = 0) -> dict:
        """Number → piece, read from the files on disk."""
        return {p.n: p for p in Wiki(self.project).pieces(doc, version)}

    def facts(self, page: str) -> dict:
        return properties((self.project / page).read_text(encoding="utf-8"))

    def page(self, name: str, body: str, **facts) -> Path:
        path = self.project / name
        lines = "".join(f"{k}: {v}\n" for k, v in {"title": path.stem, "date": "2026-03-06", "status": "draft", **facts}.items())
        path.write_text(f"---\n{lines}---\n{body}\n", encoding="utf-8")
        return path

    def everything(self, folder: Path = None) -> dict:
        """Every file under the folder with its bytes, to see what a command changed."""
        folder = folder or self.project
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    def copy(self, name: str, to: str) -> Path:
        path = self.scratch / to
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FILES / name, path)
        noon = datetime(2026, 4, 1, 12).timestamp()  # a checkout gives every file its own day
        os.utime(path, (noon, noon))
        return path

    def changed(self, name: str, part: str, old: str, new: str) -> Path:
        """A Word or Excel file of tests/files with one place in one of its parts changed."""
        path = self.scratch / name
        with zipfile.ZipFile(FILES / name) as before, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as after:
            for item in before.namelist():
                data = before.read(item)
                if item == part:
                    self.assertIn(old.encode(), data)
                    data = data.replace(old.encode(), new.encode())
                after.writestr(item, data)
        return path
