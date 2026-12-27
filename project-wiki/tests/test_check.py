"""The rule: every page names real pieces, and every quote stands in the piece it names."""
import unittest

from support import WikiTest, run


class Check(WikiTest):
    def setUp(self):
        super().setUp()
        self.add("prd-v1.docx", "security-review.doc", "door-screen.png")
        self.page("requirements/holding-time.md", '- "The library keeps an item in the locker for 72 hours." [[prd#p9]]\n- One reminder: “a day before the holding time ends” [[prd#p13]]')
        self.page("requirements/code.md", "The code works as in `src/codes.py:12`.\n\n> A pickup code must not be guessable: six digits, at most five tries.\n> [[security-review#p3]]")
        self.page("owners/desk.md", "The desk, says Dana.", assumed="true")

    def problems(self) -> list[str]:
        status, said = run("check", self.project)
        found = said.split("Open, not wrong")[0].splitlines()[1:] if "Problems:" in said else []
        self.assertEqual(status, 1 if found else 0, said)
        return found

    def test_a_correct_wiki_passes(self):
        self.assertEqual(self.problems(), [])
        said = run("check", self.project)[1]
        self.assertIn("Passed: 5 pages, 3 pointers to pieces, 3 quotes.", said)
        self.assertIn("owners/desk.md: assumed, no source yet", said)

    def test_each_fault_is_named_with_its_page_and_line(self):
        for name, body, problem in (
            ("an invented piece", "A door opens [[prd#p99]].", "decisions/it.md:6: there is no piece prd#p99"),
            ("an invented document", "A door opens [[contract#p1]].", "decisions/it.md:6: contract#p1 names no saved document"),
            ("an altered quote", 'It stays "for 27 hours" [[prd#p9]].', 'decisions/it.md:6: the quote "for 27 hours" is not in prd#p9. No saved piece has these words'),
            ("a quote from another document", '\nIt says "at most five tries" [[prd#p9]].',
             'decisions/it.md:7: the quote "at most five tries" is not in prd#p9. These words are in security-review#p3'),
            ("a quote over two pieces", '"Type the code. Open the door." [[prd#p22]]',
             'decisions/it.md:6: the quote "Type the code. Open the door." is not in prd#p22. It runs over prd#p22 and p23: quote each on its own'),
            ("curly quotation marks", "It stays “for 27 hours” [[prd#p9]].", 'decisions/it.md:6: the quote "for 27 hours" is not in prd#p9. No saved piece has these words'),
            ("words the document struck", 'It "stops working one hour ten minutes after collection" [[prd#p10]].',
             'decisions/it.md:6: the quote "stops working one hour ten minutes after collection" leaves out that words are crossed out in prd#p10'),
            ("no source", "We build it in May.", "decisions/it.md: names no piece and no line of code. Point at what it rests on, or write `assumed: true` in its properties"),
        ):
            with self.subTest(name):
                self.page("decisions/it.md", body)
                self.assertEqual(self.problems(), [f"- {problem}"])

    def test_a_changed_source_is_named(self):
        for name, problem in (("sources/confluence/original/prd-v1-original.docx", "the saved file was changed after it was saved"),
                              ("pieces/prd.md", "the pieces were edited after they were saved")):
            with self.subTest(name):
                path = self.project / name
                before = path.read_bytes()
                path.write_bytes(before.replace(b"72 hours", b"96 hours") + b"\n> more")
                self.assertIn(f"- {name}: {problem}", self.problems())
                path.write_bytes(before)

    def test_a_quote_from_a_picture_asks_for_a_look(self):
        run("picture-text", self.project, "door-screen#p1", stdin="Let someone else collect")
        self.page("requirements/friend.md", 'The screen offers "Let someone else collect" [[door-screen#p2]].')
        self.assertEqual(self.problems(), [])
        self.assertIn('the quote "Let someone else collect" rests on words an AI read from a picture (door-screen#p2)', run("check", self.project)[1])

    def test_a_status_page_too_long_to_start_from_is_named(self):
        # A new session reads STATUS.md first, so it stays short: at most 40 lines.
        (self.project / "STATUS.md").write_text("# Status\n" + "line\n" * 40)
        self.assertEqual(self.problems(), ["- STATUS.md has 41 lines. Keep it to 40: move what is settled to its own page"])


if __name__ == "__main__":
    unittest.main()
