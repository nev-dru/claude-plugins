"""Asked for: "save each source unchanged with version, date and read state", and "when a newer version arrives,
list the pieces added, changed and removed, and mark each page that rests on one check again".

prd-v2.docx differs from prd-v1.docx by the edits that files/src/make_prd.py names, and requirements-v2.xlsx from
requirements-v1.xlsx by those in make_requirements.py. The expected lists are typed from there.
"""
import unittest
from unittest import mock

import support
from support import FILES, WikiTest, run


class Saving(WikiTest):
    def test_a_file_is_saved_unchanged_with_version_date_and_read_state(self):
        self.add("prd-v1.docx", url="https://wiki.example.org/lockers")
        facts = self.facts("sources/confluence/2026-03-02-prd-v1.md")
        self.assertEqual({k: facts[k] for k in ("version", "date", "date_from", "origin", "origin_url", "original_name", "read_state")}, {
            "version": "1", "date": "2026-03-02", "date_from": "in the file", "origin": "confluence", "origin_url": "https://wiki.example.org/lockers",
            "original_name": "prd-v1.docx", "read_state": "not read"})
        self.assertEqual((self.project / facts["file"]).read_bytes(), (FILES / "prd-v1.docx").read_bytes())

    def test_the_read_state_follows_what_was_read(self):
        self.add("prd-v1.docx")
        run("read", self.project, "prd", "p1-p10")
        self.assertEqual(self.facts("sources/confluence/2026-03-02-prd-v1.md")["read_state"], "partly read")
        _, said = run("pieces", self.project, "prd", "--unread")
        self.assertTrue(said.startswith("p11 "), said[:80])
        run("read", self.project, "prd", "all")
        self.assertEqual(self.facts("sources/confluence/2026-03-02-prd-v1.md")["read_state"], "read")

    def test_the_same_file_again_changes_nothing(self):
        self.add("prd-v1.docx")
        before = self.everything()
        self.assertIn("saved already, as prd version 1", self.add("prd-v1.docx", origin="email"))
        self.assertEqual(self.everything(), before)


class NewerVersion(WikiTest):
    def test_the_second_prd_gives_exactly_its_edits(self):
        self.add("prd-v1.docx")
        before = {n: p.text for n, p in self.pieces("prd").items()}
        said = self.add("prd-v2.docx", replaces="prd")
        self.assertEqual([line for line in said.splitlines() if line.startswith(("###", "- "))], [
            "### Added: 2",
            "- [[prd#p32|p32]] heading: Where",
            "- [[prd#p33|p33]] (REQ-5): REQ-5: A borrower can extend the holding time once, by 24 hours.",
            "### Changed: 8",
            "- [[prd#p2|p2]], other text:",
            "- [[prd#p9|p9]] (REQ-1), other text:",
            "- [[prd#p16|p16]], other text:",
            "- [[prd#p25|p25]] (LOCK-REQ-31), other status:",
            "- [[prd#p28|p28]] heading, other text:",
            '- p5-p6: same words, now under "Where", before under "Goal"',
            '- p29: same words, now under "Later", before under "Release 1"',
            "### Removed: 1",
            "- [[prd-v1#p13|p13]] (REQ-4): REQ-4: The borrower gets one reminder, a day before the holding time ends.",
        ])
        self.assertIn("  - before: Doors: 24\n  - now: Doors: 18\n", said)
        now = {n: p.text for n, p in self.pieces("prd").items()}
        self.assertEqual({n for n in before if now.get(n) != before[n]}, {2, 9, 13, 16, 25, 28})

    def test_the_second_requirements_list_gives_exactly_its_edits(self):
        self.add("requirements-v1.xlsx", origin="jama")
        said = self.add("requirements-v2.xlsx", origin="jama", replaces="requirements")
        self.assertEqual([line.split(":")[0] for line in said.splitlines() if line.startswith("- ")], [
            "- [[requirements#p14|p14]] (LOCK-SYS-106)", "- [[requirements#p5|p5]] (LOCK-SYS-102), other status",
            "- [[requirements#p7|p7]] (LOCK-SYS-103), other text", "- [[requirements-v1#p8|p8]] (LOCK-SYS-104)"])
        self.assertIn("Other values only in Modified Date do not count as a change.", said)

    def test_only_a_page_on_a_changed_piece_says_check_again(self):
        self.add("prd-v1.docx")
        rests = self.page("requirements/holding-time.md", "Items stay 72 hours [[prd#p9]], with one reminder, prd#p13.", owner="Dana  # until May")
        moved = self.page("questions/large-items.md", "The desk hands them out [[pieces/prd#p29|the PRD]].")
        self.page("requirements/screen.md", "The screen shows the steps [[prd#p20]] and asks for a code [[prd#p22]].")
        self.page("decisions/pilot.md", "Version 1 said 72 hours [[prd-v1#p9]].")
        text, others = rests.read_text(), {k: v for k, v in self.everything().items() if k in ("requirements/screen.md", "decisions/pilot.md", "glossary.md", "HUB.md")}
        said = self.add("prd-v2.docx", replaces="prd")
        self.assertIn("- questions/large-items.md: p29\n- requirements/holding-time.md: p9, p13\n", said)
        mark = 'check_again:\n  - "prd#p9 changed (text) in version 2"\n  - "prd#p13 removed in version 2"\n'
        self.assertEqual(rests.read_text(), text.replace("---\nItems", f"{mark}---\nItems"))
        self.assertIn('check_again:\n  - "prd#p29 changed (section) in version 2"\n', moved.read_text())
        self.assertEqual({k: v for k, v in self.everything().items() if k in others}, others)

    def test_the_mark_goes_when_the_page_fits_the_new_version(self):
        self.add("prd-v1.docx")
        page = self.page("requirements/holding-time.md", 'It says "for 72 hours" [[prd#p9]].')
        self.add("prd-v2.docx", replaces="prd")
        status, said = run("checked", self.project, "requirements/holding-time", "read it")
        self.assertEqual(status, 1)
        self.assertIn('requirements/holding-time.md:8: the quote "for 72 hours" is not in prd#p9', said)
        page.write_text(page.read_text().replace("72", "48"))
        self.assertEqual(run("checked", self.project, "requirements/holding-time", "now 48 hours")[0], 0)
        self.assertNotIn("check_again", page.read_text())
        self.assertIn("Checked [[holding-time]] again: now 48 hours", (self.project / "timeline.md").read_text())

    def test_an_earlier_version_stays_readable(self):
        self.add("prd-v1.docx")
        self.add("prd-v2.docx", replaces="prd")
        _, said = run("show", self.project, "prd-v1#p13", "prd#p9")
        self.assertIn("version 1 of 2026-03-02", said)
        self.assertIn("REQ-4: The borrower gets one reminder", said)
        self.assertIn("for 48 hours", said)

    def test_a_piece_names_the_pages_that_rest_on_it(self):
        # Asked for: requirements, decisions and pieces under stable ids "with links both ways".
        self.add("prd-v1.docx")
        self.page("requirements/holding-time.md", "Items stay 72 hours [[prd#p9]].")
        self.page("decisions/pilot.md", "The desk holds them, prd#p8-p9.")
        self.assertIn("Pages that point at it: [[holding-time]], [[pilot]]", run("show", self.project, "prd#p9")[1])
        self.add("prd-v2.docx", replaces="prd")
        self.assertIn("Pages that point at it: none", run("show", self.project, "prd-v1#p9")[1])

    def test_what_was_read_stays_read_and_a_change_is_unread(self):
        self.add("prd-v1.docx")
        run("read", self.project, "prd", "all")
        self.add("prd-v2.docx", replaces="prd")
        self.assertIn("prd, version 2: not read yet: p2, p5-p6, p9, p16, p25, p28-p29, p32-p33", run("check", self.project)[1])

    def test_a_file_that_may_be_a_newer_version_is_asked_about(self):
        self.add("prd-v1.docx")
        renamed = self.copy("prd-v2.docx", "Lockers after the review.docx")
        before = self.everything()
        for file, reason in ((FILES / "prd-v2.docx", "It has the name of the saved document 'prd'"), (renamed, "stand in the saved document 'prd' too")):
            status, said = run("add", self.project, file, "--origin", "email")
            self.assertEqual(status, 1)
            self.assertIn(reason, said)
            self.assertIn("--replaces prd", said)
        self.assertEqual(self.everything(), before)

    def test_words_read_from_a_picture_stay_only_while_the_picture_is_the_same(self):
        for name, picture, kept in (("the same", "door-screen.png", ["Enter your 6-digit code"]), ("another", "door-screen-v2.png", [])):
            with self.subTest(name):
                self.setUp()
                first, second = self.copy("rollout.md", f"{name}/one/rollout.md"), self.copy("rollout.md", f"{name}/two/rollout.md")
                self.copy("door-screen.png", f"{name}/one/door-screen.png")
                self.copy(picture, f"{name}/two/door-screen.png")
                second.write_text(second.read_text().replace("30 March", "6 April"))
                self.add(first)
                run("picture-text", self.project, "rollout#p10", stdin="Enter your 6-digit code")
                self.add(second, replaces="rollout")
                self.assertEqual([p.text for p in self.pieces("rollout").values() if p.get("from_picture")], kept)

    def test_a_save_that_was_stopped_is_completed_by_saving_again(self):
        # Asked for: "stop the session and come back to it later".
        self.add("prd-v1.docx")
        self.page("requirements/holding-time.md", "Items stay 72 hours [[prd#p9]].")
        write = support.Wiki.add.__globals__["write"]

        def stopped(path, text):
            if path.name == "2026-03-16-prd-v2.md":
                raise KeyboardInterrupt
            write(path, text)

        with mock.patch.dict(support.Wiki.add.__globals__, {"write": stopped}), self.assertRaises(KeyboardInterrupt):
            self.add("prd-v2.docx", replaces="prd")
        self.assertEqual(run("show", self.project, "prd#p13")[0], 0, "until the save is complete, version 1 is the current one")
        self.assertIn("saving version 2 was stopped half way", run("check", self.project)[1])
        self.assertIn("### Added: 2", self.add("prd-v2.docx", replaces="prd"))
        status, said = run("check", self.project)
        self.assertEqual(status, 0, said)
        self.assertIn("requirements/holding-time.md: check again: prd#p9 changed (text) in version 2", said)


if __name__ == "__main__":
    unittest.main()
