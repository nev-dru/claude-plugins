"""Asked for: "one wiki folder per project", whose "root lives outside any repo", and "choosing between two similar projects"."""
import subprocess
import unittest

from support import WikiTest, run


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

    def test_a_taken_name_is_refused(self):
        before = self.everything()
        status, said = run("new", self.root, "pickup-lockers", "--title", "Other", "--about", "Other")
        self.assertEqual(status, 2)
        self.assertIn("exists already", said)
        self.assertEqual(self.everything(), before)


if __name__ == "__main__":
    unittest.main()
