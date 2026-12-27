"""The rule: each project has a wiki folder of its own, outside any repository, and two similar projects can be told apart."""
import subprocess
import sys
import unittest

from support import FILES, HERE, READS_PDF, WikiTest, run


class Projects(WikiTest):
    def test_a_new_project_has_the_approved_layout(self):
        self.assertEqual(sorted(p.name for p in self.project.iterdir()), [
            "HUB.md", "STATUS.md", "decisions", "glossary.md", "owners", "pieces", "questions", "requirements", "sources", "timeline.md"])

    def test_a_root_in_a_repository_is_refused(self):
        repository = self.scratch / "code"
        subprocess.run(["git", "init", "-q", repository], check=True)
        status, said = run("new", repository / "docs", "lockers", "--title", "Lockers", "--about", "Lockers")
        self.assertEqual(status, 2)
        self.assertIn("is inside the git repository", said)
        self.assertFalse((repository / "docs").exists())

    def test_the_list_tells_two_similar_projects_apart(self):
        self.start("return-lockers", "Return lockers", "Lockers where borrowers bring items back")
        run("add", self.project, self.copy("prd-v1.docx", "prd.docx"), "--origin", "confluence")
        _, said = run("list", self.root)
        first, second = said.split("return-lockers: Return lockers")
        self.assertIn("pickup-lockers: Pickup lockers", first)
        self.assertIn("about: Lockers at two library branches\n  documents: prd (version 1, not read)", first)
        self.assertIn("next: save the project's documents.", first)
        self.assertIn("about: Lockers where borrowers bring items back\n  documents: none", second)
        self.assertIn("2 projects in", second)

    def test_a_file_in_the_working_folder_is_never_run(self):
        # The program is started in code repositories and in folders of received files. Python would take a json.py there for its own.
        folder = self.scratch / "received"
        folder.mkdir()
        for name in ("argparse", "csv", "json", "zipfile", "email", "project_wiki"):
            (folder / f"{name}.py").write_text("open('was-run', 'w')\n")
        for file in ("requirements-v1.xlsx", *(["retention.pdf"] if READS_PDF else [])):
            (folder / file).write_bytes((FILES / file).read_bytes())
            done = subprocess.run([HERE.parent / "bin/project-wiki", "add", self.project, file, "--origin", "email"], cwd=folder, env={"PATH": "/usr/bin:/bin", "PROJECT_WIKI_PYTHON": sys.executable,
                                  "PYTHONPATH": str(folder)}, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            self.assertIn("pieces, in pieces/", done.stdout)
        self.assertFalse((folder / "was-run").exists())

    def test_a_taken_name_is_refused(self):
        before = self.everything()
        status, said = run("new", self.root, "pickup-lockers", "--title", "Other", "--about", "Other")
        self.assertEqual(status, 2)
        self.assertIn("exists already", said)
        self.assertEqual(self.everything(), before)


if __name__ == "__main__":
    unittest.main()
