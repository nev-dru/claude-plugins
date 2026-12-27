"""The rule: each source is saved unchanged with its version, date and read state. A wrong date or title is corrected
where it stands, because the only other way would be to delete saved files. When a newer version arrives, its
added, changed and removed pieces are listed, and each page that rests on a changed or removed one is marked.

prd-v2.docx differs from prd-v1.docx by the edits that files/src/make_prd.py names, and requirements-v2.xlsx from
requirements-v1.xlsx by those in make_requirements.py. The expected lists are typed from there.
"""
import re
import shlex
import unittest
from types import SimpleNamespace
from unittest import mock

from support import FILES, READS_PDF, WikiTest, run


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
        said = self.add("prd-v1.docx", origin="email", doc="lockers")
        for told in ("saved already, as prd version 1. Nothing changed.", "It stays under sources/confluence/", "Its name stays 'prd'"):
            self.assertIn(told, said)
        self.assertEqual(self.everything(), before)

    def test_a_wrong_date_or_title_is_corrected_where_it_stands(self):
        call = self.copy("meeting.txt", "call.txt")
        self.assertIn("Dated 2026-04-01 (the file's time on disk). If the document says another date, add the file again with --date.", self.add(call, origin="meeting"))
        run("read", self.project, "call", "all")
        self.page("decisions/codes-work-offline.md", "Doors take a stored code [[call#p5]], from [[2026-04-01-call-v1|the weekly call]].")
        pieces = self.pieces("call")
        self.assertIn("'2026-3-5' is not written like 2026-03-02", run("add", self.project, call, "--origin", "meeting", "--date", "2026-3-5")[1])

        right = {"date": "2026-03-05", "title": "Lockers, weekly call", "url": "https://wiki.example.org/calls", "their_version": "2"}
        said = self.add(call, origin="meeting", **right)
        self.assertIn("Corrected date: 2026-03-05 (before: 2026-04-01)\n  Corrected title: Lockers, weekly call (before: call)\n", said)
        self.assertNotIn("Nothing changed", said)
        page, = (self.project / "sources/meeting").glob("*.md")
        self.assertEqual(page.name, "2026-03-05-call-v1.md")
        self.assertIn("\n# Lockers, weekly call, version 1\n", page.read_text())
        self.assertEqual({k: self.facts(page)[k] for k in ("date", "date_from", "title", "origin_url", "their_version", "read_state")}, {
            "date": "2026-03-05", "date_from": "given after it was saved", "title": "Lockers, weekly call", "origin_url": "https://wiki.example.org/calls",
            "their_version": "2", "read_state": "read"})
        self.assertEqual({k: self.facts("pieces/call.md")[k] for k in ("title", "summary", "source")}, {
            "title": "Lockers, weekly call", "summary": "Version 1 of 2026-03-05, from meeting, in 9 pieces", "source": "[[2026-03-05-call-v1]]"})
        self.assertEqual(self.pieces("call"), pieces)
        self.assertIn("from [[2026-03-05-call-v1|the weekly call]]", (self.project / "decisions/codes-work-offline.md").read_text())
        self.assertEqual([name for name, data in self.everything().items() if b"2026-04-01-call-v1" in data], [], "a link to the old name is left")
        status, said = run("check", self.project)
        self.assertEqual(status, 0, said)
        before = self.everything()
        self.assertIn("Nothing changed.", self.add(call, origin="meeting", **right))
        self.assertEqual(self.everything(), before)

    def test_a_stopped_correction_is_completed_by_giving_it_again(self):
        call = self.copy("meeting.txt", "call.txt")
        self.add(call, origin="meeting")
        for page in ("call.md", "timeline.md", "2026-03-05-call-v1.md"):
            with self.subTest(stopped_before=page):
                with self.stopped_before(page):
                    self.add(call, origin="meeting", date="2026-03-05")
        self.add(call, origin="meeting", date="2026-03-05")
        self.assertEqual([p.name for p in (self.project / "sources/meeting").glob("*.md")], ["2026-03-05-call-v1.md"])
        self.assertEqual(self.facts("sources/meeting/2026-03-05-call-v1.md")["date"], "2026-03-05")
        self.assertEqual([name for name, data in self.everything().items() if b"2026-04-01-call-v1" in data], [])

    @unittest.skipUnless(READS_PDF, "the bundled PDF library needs Python 3.11")
    def test_a_pdf_saved_with_an_old_python_is_converted_by_adding_it_again(self):
        file = self.copy("retention.pdf", "retention.pdf")
        with mock.patch("project_wiki.pdf.sys", SimpleNamespace(version_info=(3, 9, 6))):
            self.assertIn("Dated 2026-04-01 (the file's time on disk)", self.add(file))
            self.page("requirements/deletion.md", "The policy [[retention#p1]] says how long.")
            self.assertIn("Still not converted: The whole file: Reading a PDF needs Python 3.11 or later, and this is 3.9.", self.add(file))
        said = self.add(file)
        self.assertIn("retention.pdf: saved already, as retention version 1, and converted again now", said)
        self.assertIn("- requirements/deletion.md: p1\n", said)
        self.assertIn("RET-1", [p.get("id") for p in self.pieces("retention").values()])
        page, = (self.project / "sources/confluence").glob("*-retention-v1.md")
        self.assertNotIn("needs Python 3.11", page.read_text())
        self.assertEqual([self.facts(page)[k] for k in ("title", "date", "date_from")], ["How long we keep pickup data", "2026-12-27", "in the file"])
        self.assertEqual((self.facts(page)["read_state"], self.facts(page)["piece_count"]), ("not read", str(len(self.pieces("retention")))))
        self.assertIn("requirements/deletion.md:8: there is no piece retention#p1", run("check", self.project)[1])

    def test_adding_a_file_again_takes_in_what_was_missing(self):
        folder = self.copy("rollout.md", "export/rollout.md").parent
        orders = folder / "orders.csv"
        orders.write_text("Need,Phase\nREQ-7 open every door,Agreed\nREQ-8 count the doors,Draft\n")
        self.add(folder / "rollout.md", orders)
        run("read", self.project, "rollout", "all")
        self.page("requirements/steps.md", "The first step is on 23 March [[rollout#p5]], and all doors open [[orders#p2]].")
        before = self.pieces("rollout")
        self.copy("door-screen.png", "export/door-screen.png")
        self.assertIn("converted again now", self.add(folder / "rollout.md"))
        now = self.pieces("rollout")
        self.assertEqual({n: p.text for n, p in now.items() if n in before}, {n: p.text for n, p in before.items()})
        self.assertEqual([p.get("kind") for n, p in now.items() if n not in before], ["picture"])
        self.add(orders, status_column="Phase")
        self.assertEqual([p.get("status") for p in self.pieces("orders").values()], ["", "Agreed", "Draft"])
        status, said = run("check", self.project)
        self.assertEqual(status, 0, said)
        self.assertNotIn("check again", said)
        self.assertIn(f"rollout, version 1: not read yet: p{max(now)}\n", said)

    def test_adding_a_page_again_takes_in_its_pictures_beside_its_icons(self):
        page = self.scratch / "export/desk.html"
        page.parent.mkdir()
        page.write_text('<html><body><p>Bags are kept <img class="emoticon" src="tick.png" alt="(tick)"> for five days.</p><img src="shelf.png" alt="The shelf"></body></html>')
        self.add(page)
        self.assertEqual([p.text for p in self.pieces("desk").values()], ["Bags are kept (tick) for five days."])
        self.copy("door-screen.png", "export/tick.png")
        self.copy("door-screen-v2.png", "export/shelf.png")
        self.assertIn("converted again now", self.add(page))
        self.assertEqual({n: p.text for n, p in self.pieces("desk").items()}, {1: "Bags are kept (tick) for five days.", 2: "(tick)", 3: "The shelf"})

    def test_a_saved_piece_keeps_its_words_and_the_user_is_told_why(self):
        page = self.scratch / "bags.html"
        page.write_text("<table><tr><td>Rule no.</td><td>REQ-21</td></tr><tr><td>Text</td><td>A bag gets a paper tag.</td></tr></table>")
        self.add(page)
        before = self.everything()
        said = self.add(page, id_column="Rule no.")
        self.assertIn("Nothing changed.\n  Converting it again now would change or drop p1-p2. Pages can rest on these", said)
        self.assertIn("export the document anew and add that with --replaces bags.\n", said)
        self.assertEqual(self.everything(), before)
        page.write_text(f"{page.read_text()}<!-- exported again -->")
        self.add(page, replaces="bags", id_column="Rule no.")
        self.assertEqual([p.get("id") for p in self.pieces("bags").values()], ["REQ-21"])
        self.assertNotIn("Converting", self.add(page, id_column="Rule no."))

    def test_a_stopped_first_save_is_completed_by_saving_again(self):
        with self.stopped_before("2026-03-02-prd-v1.md"):
            self.add("prd-v1.docx")
        self.assertIn("prd-v1.docx: saved as prd version 1", self.add("prd-v1.docx"))
        status, said = run("check", self.project)
        self.assertEqual(status, 0, said)
        self.assertEqual([p.name for p in (self.project / "pieces").glob("*.md")], ["prd.md"])

    def test_a_long_document_is_read_to_its_end_by_the_printed_commands(self):
        # Claude Code shows about 30,000 letters of a command's output, so a long document comes in parts.
        def rules(numbers) -> str:
            return "".join(f"REQ-{n}: Door {n} of the long wall opens within {n} seconds, and the screen beside it shows the steps for a borrower who has never used one.\n\n" for n in numbers)

        def read_on() -> list[int]:
            seen, command, outputs = [], ["pieces", self.project, "long", "--unread"], 0
            while command:
                status, said = run(*command)
                self.assertEqual(status, 0, said)
                self.assertLess(len(said), 30_000)
                outputs += 1
                seen += [int(n) for n in re.findall(r"^p(\d+)", said, re.M)]
                noted = re.search(r"^When you have read them: project-wiki (.+)$", said, re.M)
                self.assertEqual(run(*shlex.split(noted[1]))[0], 0)
                onward = re.search(r"^Go on with: project-wiki (.+)$", said, re.M)
                command = shlex.split(onward[1]) if onward else None
            self.assertGreater(outputs, 1)
            return seen

        file = self.scratch / "long.txt"
        file.write_text(rules(range(1, 401)))
        self.add(file)
        self.assertEqual(read_on(), list(range(1, 401)))
        # The newer version has other words in every rule, and new ones in the middle, whose numbers come after all others.
        file.write_text((rules(range(1, 301)) + rules(range(901, 911)) + rules(range(301, 401))).replace("borrower", "visitor"))
        self.add(file, replaces="long")
        self.assertEqual(read_on(), [*range(1, 301), *range(401, 411), *range(301, 401)])
        page, = (self.project / "sources/confluence").glob("*-long-v2.md")
        self.assertEqual(self.facts(page)["read_state"], "read")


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

    def test_a_new_export_of_the_same_issues_is_no_change(self):
        # Jira's own export for Excel is a page in HTML with the name .xls. "Updated" and "Last Viewed" are new in each one.
        def export(updated: str) -> str:
            rows = "".join(f"<tr><td>LOCK-{n}</td><td>{name}</td><td>To Do</td><td>{updated}</td></tr>" for n, name in ((12, "Make a code"), (13, "Tell staff")))
            return ("<html><body><table><tr><td colspan=4>Lockers board</td></tr></table><table><tr><th>Key</th><th>Summary</th><th>Status</th><th>Updated</th></tr>"
                    f"{rows}</table></body></html>")

        first, second = self.scratch / "issues-1.xls", self.scratch / "issues-2.xls"
        first.write_text(export("02/Mar/26 9:00 AM"))
        second.write_text(export("09/Mar/26 8:15 AM"))
        self.add(first, doc="issues", origin="jira")
        said = self.add(second, replaces="issues", origin="jira")
        self.assertIn("### Changed: 0", said)
        self.assertIn("Other values only in Updated do not count as a change.", said)
        self.assertEqual([p.get("id") for p in self.pieces("issues").values()][-2:], ["LOCK-12", "LOCK-13"])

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
        now = self.facts("sources/confluence/2026-03-16-prd-v2.md"), self.facts("pieces/prd.md")
        self.add("prd-v1.docx", date="2026-02-27")
        self.assertIn("version 1 of 2026-02-27", run("show", self.project, "prd-v1#p13")[1])
        self.assertEqual(self.facts("pieces/earlier/prd-v1.md")["source"], "[[2026-02-27-prd-v1]]")
        self.assertEqual((self.facts("sources/confluence/2026-03-16-prd-v2.md"), self.facts("pieces/prd.md")), now)

    def test_a_document_that_goes_back_to_an_earlier_text_gets_a_newer_version(self):
        self.add("prd-v1.docx")
        self.add("prd-v2.docx", replaces="prd")
        self.page("requirements/longer.md", "A borrower can ask for 24 hours more [[prd#p33]].")
        first = {k: v for k, v in self.everything().items() if "prd-v1" in k}
        said = self.add("prd-v1.docx", replaces="prd", date="2026-03-20")
        self.assertIn("prd-v1.docx: saved as prd version 3:", said)
        self.assertEqual([line for line in said.splitlines() if line.startswith(("### ", "- [[prd-v2", "- [[prd#p34", "- requirements"))], [
            "### Added: 1",
            "- [[prd#p34|p34]] (REQ-4): REQ-4: The borrower gets one reminder, a day before the holding time ends.",
            "### Changed: 8",
            "### Removed: 2",
            "- [[prd-v2#p32|p32]] heading: Where",
            "- [[prd-v2#p33|p33]] (REQ-5): REQ-5: A borrower can extend the holding time once, by 24 hours.",
            "- requirements/longer.md: p33",
        ])
        self.assertEqual({k: v for k, v in self.everything().items() if "prd-v1" in k}, first)
        self.assertIn("  Corrected date: 2026-03-21 (before: 2026-03-20)\n", self.add("prd-v1.docx", date="2026-03-21"))
        self.assertEqual([p.name for p in sorted((self.project / "sources/confluence").glob("*.md"))], [
            "2026-03-02-prd-v1.md", "2026-03-16-prd-v2.md", "2026-03-21-prd-v3.md"])
        status, said = run("check", self.project)
        self.assertEqual(status, 0, said)
        # A date meant for version 1 goes to version 3, which is the same file, so the user has to hear that it does not fit there.
        self.assertIn("Its date, 2026-02-27, is before the date of version 2, 2026-03-16.", self.add("prd-v1.docx", date="2026-02-27"))

    def test_what_is_said_of_a_newer_save_is_not_written_on_an_earlier_one(self):
        self.add("prd-v1.docx")
        self.add("prd-v2.docx", replaces="prd")
        self.add("rollout.md")
        before = self.everything()
        self.assertIn("The current one is version 2. If the document went back to this text, add it with --replaces prd.", self.add("prd-v1.docx"))
        for name, flags, reason in (
            ("a later date", ("--date", "2026-03-20"), "the date 2026-03-20 is later than that of version 2, 2026-03-16. If the document went back to this text, "
                                                       "it is a newer version: add it with --replaces prd."),
            ("restored on the same day", ("--date", "2026-03-16", "--their-version", "10"), "the own version 10 is later than that of version 2, 2."),
            ("a version of another document", ("--replaces", "rollout", "--date", "2026-02-27"), "It is saved already, as version 1 of 'prd', and one file belongs to one document."),
            ("another document", ("--new", "--doc", "faq", "--date", "2026-02-27"), "It is saved already, as version 1 of 'prd', and one file belongs to one document."),
        ):
            with self.subTest(name):
                status, said = run("add", self.project, FILES / "prd-v1.docx", "--origin", "confluence", *flags)
                self.assertEqual(status, 1)
                self.assertIn("NOT SAVED.", said)
                self.assertIn(reason, said)
        self.assertEqual(self.everything(), before)

    def test_a_piece_names_the_pages_that_rest_on_it(self):
        # Pages link to pieces only, so the way back from a piece has to be looked up.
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
        # Work on a project stops and goes on in another session, also in the middle of a save.
        self.add("prd-v1.docx")
        self.page("requirements/holding-time.md", "Items stay 72 hours [[prd#p9]].")
        with self.stopped_before("2026-03-16-prd-v2.md"):
            self.add("prd-v2.docx", replaces="prd")
        self.assertEqual(run("show", self.project, "prd#p13")[0], 0, "until the save is complete, version 1 is the current one")
        self.assertIn("saving version 2 was stopped half way", run("check", self.project)[1])
        self.assertIn("### Added: 2", self.add("prd-v2.docx", replaces="prd"))
        status, said = run("check", self.project)
        self.assertEqual(status, 0, said)
        self.assertIn("requirements/holding-time.md: check again: prd#p9 changed (text) in version 2", said)


if __name__ == "__main__":
    unittest.main()
