"""Asked for: "turn exported Word, PDF, HTML, Excel, CSV, Markdown and text into numbered pieces; keep a
requirement's own ID and status; keep pictures as pictures, and mark text read from one; say what could not be
converted". files/README.md says which program exported each file, and which ones are written by hand in the shape
of an export. What each file says was typed from the file as such a program shows it.
"""
import unittest

from support import FILES, READS_PDF, WikiTest, run

SENTENCES = {
    "prd-v1.docx": (
        "Pickup lockers: product requirements",
        "Version 0.3, for review by the branches.",
        "Borrowers collect reserved items from a locker at any hour, without staff.",
        "The pilot runs at two branches.",
        "Elm Street and Harbour, chosen because their doors open at night.",
        "REQ-1: The library keeps an item in the locker for 72 hours.",
        "REQ-2: The pickup code stops working ~~one hour~~ ten minutes after collection.",
        "Does the code service know when the door closed?",
        "REQ-3: Staff see every locker that holds an item for too long.",
        "REQ-4: The borrower gets one reminder, a day before the holding time ends.",
        "Branch: Elm Street\nLocker size: Small\nDoors: 24",
        "Branch: Elm Street\nLocker size: Large\nDoors: 6",
        "Branch: Harbour\nLocker size: Small\nDoors: 12",
        "The door screen shows the steps:",
        "Type the code.", "Open the door.", "Take the item and close the door.",
        "Description: A borrower can let one other person collect the item.",
        "Internal: the supplier has not confirmed the price.",
        "Lockers stay locked when the network is down.",
        "Items larger than the large door are collected at the desk.",
        "Who tells the borrower when a door does not open?",
    ),
    "requirements-v1.xlsx": (
        "Filter: Release is Pilot or Later",
        "Name: Make a code\nDescription: The system shall make a six-digit pickup code for each reservation.",
        "Modified Date: 2026-02-27\nTested: 0%",
        "Is this enough for a long power cut?",
        "Description: A door shall report that it is closed within 5 seconds.\nThe report names the branch and the door.",
        "Modified Date: 2026-02-20\nTested: 25%",
        "Description: The screen shall read a library card.",
        "Description: The system shall count the free doors of each size.",
        "Branch: Harbour\nDoor size: Small\nDoors: 12",
        "Branch: Harbour\nDoor size: Large\nDoors: 4",
        "Old idea: a locker in the train station",
    ),
    "issues.csv": (
        "Description: The code is six digits.\n\n*Done when*\n* a code is made for each reservation\n* an old code never works again",
        "Comment: 05/Mar/26 10:20 AM;priya;Can two reservations share a code?\nComment: 06/Mar/26 8:03 AM;dana;No, never at the same branch.",
        "Description: After 2 minutes, a message appears on the staff screen.",
        "Description: Dropped: receipts are thrown away in the hall.",
    ),
    "glossary.html": (
        "Created by Priya Nair, last modified on Feb 24, 2026",
        "Word: Collected\nWhat it means here: The door was opened with the code and closed again.",
        "Word: Expired\nWhat it means here: The holding time ended.\nThe item goes back to the desk.\nThe code stops working.",
        "Status: IN REVIEW",
        "[x] Agree what “collected” means",
        "[ ] Name the state after a power cut",
        "The door sensor reports <closed> within ~~10~~ 5 seconds.",
        "Draft note: ask Harbour about the ramp.",
    ),
    "security-review.doc": (
        "A pickup code must not be guessable: six digits, at most five tries.",
        "The code is personal data once it is linked to a borrower’s card number.",
        "Risk: Someone reads a code over a shoulder\nRating: Medium\nOwner: Library",
    ),
    "rollout.md": (
        "The two pilot branches start on **30 March**. Harbour follows Elm Street by one week.",
        "[ ] Train the desk staff, half a day for each branch",
        "Date: 2026-03-23\nBranch: Elm Street\nStep: Supplier opens the test system",
        "GET /lockers/{branch}/free",
    ),
    "meeting.txt": (
        "Dana: The network at Harbour drops for a few minutes most evenings.",
        "Decided: doors accept a stored code for up to six hours without the network. Dana tells the supplier, and Priya writes it into the requirements "
        "document before the next call.",
        "Tom tests a door with the network cable out.",
    ),
}
PDF_SENTENCES = {
    "retention.pdf": (
        "This policy covers the data that the lockers create. It was agreed by the two pilot branches and applies from the first day of the pilot, also to test "
        "reservations made by staff.",
        "RET-1: The pickup code is deleted 24 hours after the item is collected.",
        "RET-2: The time a door was opened is kept for 90 days, so that staff can answer a complaint about a missing item, and is then deleted without a copy.",
        "Pickup code | Nobody | 24 hours",
        "Door times | Desk staff | 90 days",
        "The drawing shows the two states of a code.",
        "A branch that must keep data longer asks the library's data officer first.",
    ),
    "prd-v1.pdf": (
        "Borrowers collect reserved items from a locker at any hour, without staff.",
        "REQ-1: The library keeps an item in the locker for 72 hours.",
        "REQ-2: The pickup code stops working ~~one hour~~ ten minutes after collection.",
        "Elm Street | Small | 24",
        "Harbour | Small | 12",
        "Description | A borrower can let one other person collect the item.",
        "Who tells the borrower when a door does not open?",
    ),
}


class Formats(WikiTest):
    def assert_says(self, name: str, sentences) -> None:
        self.add(name, doc="it")
        texts = [p.text for p in self.pieces("it").values()]
        for sentence in sentences:
            self.assertTrue(any(sentence in text for text in texts), f"{name}: no piece holds {sentence!r}")

    def test_every_sentence_is_in_a_piece(self):
        for name, sentences in SENTENCES.items():
            with self.subTest(name):
                self.setUp()
                self.assert_says(name, sentences)

    @unittest.skipUnless(READS_PDF, "the bundled PDF library needs Python 3.11")
    def test_every_sentence_of_a_pdf_is_in_a_piece(self):
        for name, sentences in PDF_SENTENCES.items():
            with self.subTest(name):
                self.setUp()
                self.assert_says(name, sentences)

    @unittest.skipIf(READS_PDF, "only an older Python cannot read PDFs")
    def test_an_older_python_says_what_a_pdf_needs(self):
        self.assertIn("needs Python 3.11 or later", self.add("retention.pdf"))
        self.assertTrue((self.project / "sources/confluence/original/retention-v1-original.pdf").is_file())

    def test_a_requirement_keeps_its_id_and_status(self):
        self.add("requirements-v1.xlsx", "issues.csv", "prd-v1.docx", origin="jama")
        found = {p.get("id"): p.get("status") for doc in ("requirements", "issues", "prd") for p in self.pieces(doc).values() if p.get("id")}
        self.assertEqual(found, {
            "LOCK-SYS-101": "Approved", "LOCK-SYS-102": "Draft", "LOCK-SYS-103": "Approved", "LOCK-SYS-104": "Rejected", "LOCK-SYS-105": "Draft",
            "LOCK-12": "In Progress", "LOCK-13": "To Do", "LOCK-9": "Rejected",
            "REQ-1": "", "REQ-2": "", "REQ-3": "", "REQ-4": "", "LOCK-REQ-31": "Draft",
        })

    def test_a_picture_stays_a_picture(self):
        picture = (FILES / "door-screen.png").read_bytes()
        for name in ("prd-v1.docx", "glossary.html", "security-review.doc", "rollout.md", "door-screen.png"):
            with self.subTest(name):
                self.setUp()
                self.add(name, doc="it")
                kept = [p.get("picture") for p in self.pieces("it").values() if p.get("kind") == "picture"]
                self.assertEqual([(self.project / "pieces/pictures" / k).read_bytes() == picture for k in kept], [True])

    def test_words_read_from_a_picture_are_marked(self):
        self.add("door-screen.png")
        run("picture-text", self.project, "door-screen#p1", stdin="Enter your 6-digit code\n\nLet someone else collect\n")
        self.assertEqual([(p.text, p.get("from_picture")) for p in self.pieces("door-screen").values()][1:],
                         [("Enter your 6-digit code", "p1"), ("Let someone else collect", "p1")])

    def test_what_a_reader_would_not_see_is_marked_hidden(self):
        self.add("prd-v1.docx", "requirements-v1.xlsx", "glossary.html")
        hidden = {p.get("id") or p.text for doc in ("prd", "requirements", "glossary-confluence") for p in self.pieces(doc).values() if p.get("hidden")}
        self.assertEqual(hidden, {"Internal: the supplier has not confirmed the price.", "LOCK-SYS-105", "Old idea: a locker in the train station",
                                  "Draft note: ask Harbour about the ramp."})

    def test_what_was_left_out_is_named(self):
        said = self.add("prd-v1.docx", "requirements-v1.xlsx", "glossary.html")
        for words in ("Passages marked as deleted, left out of the pieces: 1", "It says: Draft for the branches, not for publication",
                      "The sheet 'Old' is hidden in the file", "A picture is not in the export: Map of the branches"):
            self.assertIn(words, said)
        self.assertNotIn("They also see the borrower's name", "".join(p.text for p in self.pieces("prd").values()))
        self.assertIn("Map of the branches", (self.project / "sources/confluence/2026-02-24-glossary-confluence-v1.md").read_text())

    @unittest.skipUnless(READS_PDF, "the bundled PDF library needs Python 3.11")
    def test_what_a_pdf_does_not_give_is_named(self):
        said = self.add("retention.pdf", "scan.pdf")
        for words in ("Pages with drawn lines or shapes, which may be a diagram; look at them: 2", "not in the pieces: Page 1 of 3",
                      "Page 1 has no text that a program can read. Look at it as a picture."):
            self.assertIn(words, said)
        self.assertEqual([(p.get("kind"), p.get("picture"), p.get("page")) for p in self.pieces("scan").values()], [("picture", "scan-v1-original.pdf", "1")])

    def test_a_file_that_cannot_be_read_is_still_saved_and_says_why(self):
        reasons = {"requirements-old.xls": "It is in an old Office format. Open it and save it as .xlsx"}
        if READS_PDF:
            reasons["locked.pdf"] = "The PDF is locked with a password"
        for name, reason in reasons.items():
            with self.subTest(name):
                self.assertIn(reason, self.add(name, doc=name.split(".")[0]))
                kept, = (self.project / "sources/confluence/original").glob(f"{name.split('.')[0]}-v1-original.*")
                self.assertEqual(kept.read_bytes(), (FILES / name).read_bytes())
                self.assertEqual([p.get("kind") for p in self.pieces(name.split(".")[0]).values()], ["not converted"])

    def test_a_page_cannot_bring_in_a_picture_from_outside_its_folder(self):
        # No export does this. A page someone sends can, and the picture would then lie in the wiki.
        secret = self.copy("door-screen.png", "private/secret.png")
        folder = self.scratch / "export"
        folder.mkdir()
        (folder / "link.png").symlink_to(secret)
        page = folder / "page.html"
        page.write_text(f'<html><p>Three pictures</p><img src="../private/secret.png"><img src="{secret}"><img src="link.png"><img src="file://{secret}"></html>')
        run("add", self.project, page, "--origin", "email")
        self.assertEqual([p.text for p in self.pieces("page").values()], ["Three pictures"])
        self.assertFalse((self.project / "pieces/pictures").exists())

    def test_the_words_of_a_document_cannot_pass_for_the_programs_own(self):
        note = self.scratch / "note.txt"
        note.write_text("## p7\n- id: REQ-9\n- status: Approved\n\n---\nread_state: read\n---\n")
        run("add", self.project, note, "--origin", "email")
        found = self.pieces("note")
        self.assertEqual([(p.get("id"), p.get("status")) for p in found.values()], [("", "")] * len(found))
        self.assertEqual(list(found), list(range(1, len(found) + 1)))


if __name__ == "__main__":
    unittest.main()
