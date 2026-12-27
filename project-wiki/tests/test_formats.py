"""The rule: every sentence of a document is in a piece, or the program names what it left out. A requirement keeps its
own ID and status, a picture stays a picture, and what someone read from a picture is marked.

files/README.md says which program exported each file, and which ones are written by hand in the shape of an export.
What each file says was typed from the file as such a program shows it.
"""
import os
import unittest
from email.message import EmailMessage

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

    def test_a_number_that_word_makes_is_part_of_the_text(self):
        self.add("desk-rules.docx")
        self.assertEqual([(p.get("id"), p.get("status"), p.text) for p in self.pieces("desk-rules").values() if p.get("id")], [
            ("DESK-1", "Agreed", "ID: DESK-1\nRule: Staff check the library card.\nStatus: Agreed"),
            ("DESK-2", "Dropped", "ID: DESK-2\nRule: ~~Staff phone the borrower.~~\nStatus: Dropped"),
            ("DESK-3", "Draft", "ID: DESK-3\nRule: Staff keep a list of lost bags.\nStatus: Draft")])

    def test_crossed_out_words_do_not_read_as_valid(self):
        # Word crosses out by the style of a paragraph, by the style that one is based on, or by a style for single words.
        # LibreOffice leaves out the link between the first two.
        word = self.changed("desk-rules.docx", "word/styles.xml", '<w:name w:val="List"/>', '<w:name w:val="List"/><w:basedOn w:val="BodyText"/>')
        page = self.scratch / "page.html"
        page.write_text("""<html><head><title>Desk</title><style>/* one editor's */ .c1, p.c2 {color: #999; text-decoration:line-through}</style></head><body>
            <p>Staff help <span style="text-decoration: line-through;">at night</span> in the morning.</p><p class="c4 c2">Staff carry bags.<p>Staff smile.
            <table><tr><th>ID</th><th>Rule</th><th>Status</th></tr><tr style="text-decoration-line: line-through"><td>DESK-8<td>Staff lend a pen.<td>Agreed
            <tr><td>DESK-9<td>Staff sell <span class="c1">pens</span> bags.<td>Agreed</table></body></html>""")
        for file, wanted, ids in (
            (word, ["~~Staff print a slip for each locker.~~", "~~The slip names the borrower.~~", "A bag stays at the desk for ~~three~~ five days.",
                    "ID: DESK-2\nRule: ~~Staff phone the borrower.~~\nStatus: Dropped"], ["DESK-2"]),
            (FILES / "desk-rules.xlsx", ["ID: ~~DESK-2~~\nRule: ~~Staff phone the borrower.~~\nStatus: ~~Agreed~~", "ID: DESK-3\nRule: A bag stays ~~three~~ five days.\nStatus: Draft",
                                         "ID: ~~DESK-5~~\nRule: ~~Staff print a slip.~~ Only at Harbour.\nStatus: Draft"], ["DESK-2", "DESK-3", "DESK-5"]),
            (page, ["Staff help ~~at night~~ in the morning.", "~~Staff carry bags.~~", "ID: ~~DESK-8~~\nRule: ~~Staff lend a pen.~~\nStatus: ~~Agreed~~",
                    "ID: DESK-9\nRule: Staff sell ~~pens~~ bags.\nStatus: Agreed"], ["DESK-8", "DESK-9"]),
        ):
            with self.subTest(file.name):
                self.setUp()
                self.add(file, doc="it")
                crossed = [p for p in self.pieces("it").values() if "~~" in p.text]
                self.assertEqual([p.text for p in crossed], wanted)
                self.assertEqual([p.get("id") for p in crossed if p.get("id")], ids)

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

    def test_what_stands_beside_the_text_is_named(self):
        page = self.scratch / "form.html"
        page.write_text("""<html><body><p>Read <a href="https://wiki.example.org/bags">the page on bags</a>, <a href="#top">the top</a> or <a href="mailto:desk@example.org">desk@example.org</a>.</p>
            <form><p>Name <input type="text" value="Dana"> <input type="hidden" value="t1"></p><p><input type="radio" checked> small <input type="radio"> large</p>
            <select><option>Harbour</option></select><button>Send</button></form></body></html>""")
        for file, notes in (
            (FILES / "desk-rules.docx", ["Links whose address is not in the pieces; the file has it: 1"]),
            (FILES / "desk-rules.xlsx", ["The sheet 'Rules' crosses out cells by a rule about their values. The pieces do not show which; look at the sheet.",
                                         "The page header of the sheet 'Rules' is not in the pieces. It says: For staff only", "Links whose address is not in the pieces; the file has it: 1"]),
            (page, ["Links whose address is not in the pieces; the file has it: 1", "Fields of a form with something typed in, which is not in the pieces: 1",
                    "Parts of the page of the kind <select>, which are not converted: 1", "Parts of the page of the kind <button>, which are not converted: 1"]),
        ):
            with self.subTest(file.name):
                self.setUp()
                said = self.add(file, doc="it")
                self.assertEqual([line[4:] for line in said.splitlines() if line.startswith("  - ")], notes)
        self.assertIn("[x] small [ ] large", [p.text for p in self.pieces("it").values()])

    def test_a_text_box_on_a_sheet_is_a_piece(self):
        self.add("desk-rules.xlsx")
        self.assertIn("The numbers are from the count in spring.", [p.text for p in self.pieces("desk-rules").values()])

    def test_lines_and_formulas_in_a_text_box_do_not_run_together(self):
        box = '<a:t>The numbers are</a:t></a:r><a:br><a:rPr/></a:br><a:r><a:t>counted as </a:t></a:r><a14:m xmlns:a14="urn:a14" xmlns:m="urn:m"><m:oMath><m:r><m:t>n=12</m:t></m:r></m:oMath></a14:m><a:r><a:t>.</a:t></a:r>'
        said = self.add(self.changed("desk-rules.xlsx", "xl/drawings/drawing1.xml", "<a:t>The numbers are from the count in spring.</a:t></a:r>", box))
        self.assertIn("The numbers are\ncounted as n=12.", [p.text for p in self.pieces("desk-rules").values()])
        self.assertIn("Formulas, kept as plain characters without their layout: 1\n", said)

    def test_a_mail_gives_its_words_and_names_its_files(self):
        mail = EmailMessage()
        for name, value in (("From", "Tom Berg <tom@example.org>"), ("To", "dana@example.org"), ("Subject", "Bags at the desk"), ("Date", "Thu, 05 Mar 2026 09:12:00 +0100")):
            mail[name] = value
        mail.set_content("The desk keeps bags for five days.")
        mail.add_alternative('<html><body><p>The desk keeps bags for <b>five</b> days.</p><img src="cid:screen"></body></html>', subtype="html")
        picture = (FILES / "door-screen.png").read_bytes()
        mail.get_payload()[1].add_related(picture, "image", "png", cid="<screen>")
        mail.add_attachment(b"branch;bags\nHarbour;12\n", maintype="text", subtype="csv", filename="bags.csv")
        mail.add_attachment(picture[:-1] + b"!", maintype="image", subtype="png", filename="shelf.png")
        only_text = EmailMessage()
        only_text["From"], only_text["Subject"] = "Dana Reyes <dana@example.org>", "Umbrellas"
        only_text.set_content("The desk keeps umbrellas f\u00fcr one month.", cte="base64")
        for name, message in (("bags.eml", mail), ("umbrellas.eml", only_text)):
            (self.scratch / name).write_bytes(message.as_bytes())
        said = self.add(self.scratch / "bags.eml", self.scratch / "umbrellas.eml", origin="email")
        self.assertIn("These files in it are not converted. Save each on its own and add it: bags.csv, shelf.png\n", said)
        self.assertEqual([(p.get("kind"), p.text) for p in self.pieces("bags").values()], [
            ("properties", "From: Tom Berg <tom@example.org>\nTo: dana@example.org\nDate: Thu, 05 Mar 2026 09:12:00 +0100\nSubject: Bags at the desk"),
            ("", "The desk keeps bags for five days."), ("picture", "Picture: cid:screen")])
        self.assertEqual({k: v for k, v in self.facts("sources/email/2026-03-05-bags-v1.md").items() if k in ("title", "date_from")}, {"title": "Bags at the desk", "date_from": "in the file"})
        self.assertEqual([p.text for p in self.pieces("umbrellas").values()][1:], ["The desk keeps umbrellas f\u00fcr one month."])

    def test_a_mail_that_says_the_same_as_text_and_as_page_is_read_once(self):
        mail = EmailMessage()
        mail["From"], mail["Subject"] = "Tom Berg <tom@example.org>", "Bags at the desk"
        mail.set_content("The desk keeps bags for five days.\n\nREQ-21: A bag gets a paper tag.")
        mail.add_alternative("<html><body><p>The desk keeps bags for five days.</p><p>REQ-21: A bag gets a paper tag.</p></body></html>", subtype="html")
        (self.scratch / "bags.eml").write_bytes(mail.as_bytes())
        self.add(self.scratch / "bags.eml", origin="email")
        self.assertEqual([p.text for p in self.pieces("bags").values()][1:], ["The desk keeps bags for five days.", "REQ-21: A bag gets a paper tag."])

    def test_a_mail_is_known_below_any_number_of_header_lines(self):
        passed = "".join(f"Received: from mx{n}.example.org (mx{n}.example.org [192.0.2.{n}])\r\n\tby mx{n + 1}.example.org with ESMTPS; Thu, 05 Mar 2026 09:12:{n:02} +0100\r\n" for n in range(1, 60))
        mail = (f"X-Mozilla-Status: 0001\r\nX-Mozilla-Status2: 00000000\r\n{passed}From: Tom Berg <tom@example.org>\r\nSubject: Bags\r\nMIME-Version: 1.0\r\n"
                "Content-Type: text/plain; charset=iso-8859-2\r\nContent-Transfer-Encoding: 8bit\r\n\r\nThe desk in \u0141\xf3d\u017a keeps bags for five days.\r\n")
        (self.scratch / "bags.eml").write_bytes(mail.encode("iso-8859-2"))
        said = self.add(self.scratch / "bags.eml", origin="email")
        self.assertEqual([p.text for p in self.pieces("bags").values()], ["From: Tom Berg <tom@example.org>\nSubject: Bags", "The desk in \u0141\xf3d\u017a keeps bags for five days."])
        self.assertNotIn("Not converted", said)

    @unittest.skipUnless(READS_PDF, "the bundled PDF library needs Python 3.11")
    def test_what_lies_over_a_pdf_page_is_named(self):
        import pypdf
        from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, TextStringObject

        def mark(kind: str, **more) -> DictionaryObject:
            facts = {"Type": NameObject("/Annot"), "Subtype": NameObject(f"/{kind}"), "Rect": ArrayObject(FloatObject(n) for n in (80, 80, 200, 100)), **more}
            return DictionaryObject({NameObject(f"/{name}"): value for name, value in facts.items()})

        writer = pypdf.PdfWriter(clone_from=FILES / "retention.pdf")
        link = DictionaryObject({NameObject("/S"): NameObject("/URI"), NameObject("/URI"): TextStringObject("https://wiki.example.org/retention")})
        for page, made in ((0, mark("StrikeOut")), (0, mark("Link", A=link)), (1, mark("Text", Contents=TextStringObject("Is 90 days enough?"))),
                           (2, mark("Widget", FT=NameObject("/Tx"), T=TextStringObject("agreed"), V=TextStringObject("Dana")))):
            writer.add_annotation(page, made)
        writer.add_attachment("counts.csv", b"door;opened\n1;12\n")
        writer.write(self.scratch / "marked.pdf")
        said = self.add(self.scratch / "marked.pdf")
        for note in ("Words are crossed out by a mark laid over the page, and the pieces show them as if they still held. Look at the pages: 1\n",
                     "Comments, highlights or stamps laid over the page are not in the pieces. Look at the pages: 2\n",
                     "What was typed into the fields of a form is not in the pieces. Look at the pages: 3\n",
                     "Links whose address is not in the pieces; the file has it: 1\n", "Save each on its own and add it: counts.csv\n"):
            self.assertIn(note, said)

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

    def test_a_list_or_a_page_is_not_taken_for_a_picture(self):
        for name, text, kept in (("parts.csv", "BMS_ID,Name\n7,Door sensor\n", ["BMS_ID | Name", "BMS_ID: 7\nName: Door sensor"]),
                                 ("page.html", '<!-- saved from the web --><html><body><p>Doors</p><svg xmlns="http://www.w3.org/2000/svg"></svg></body></html>', ["Doors"]),
                                 ("mail.txt", "The file begins with %PDF-1.7, says Tom.", ["The file begins with %PDF-1.7, says Tom."])):
            with self.subTest(name):
                (self.scratch / name).write_text(text)
                self.add(self.scratch / name, doc=name.split(".")[0])
                self.assertEqual([p.text for p in self.pieces(name.split(".")[0]).values()], kept)
        drawing = self.scratch / "drawing"
        drawing.write_text('<?xml version="1.0"?>\n<!-- a door -->\n<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "svg11.dtd">\n<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>')
        self.add(drawing)
        self.assertEqual([p.get("picture") for p in self.pieces("drawing").values()], ["drawing-v1-p1.svg"])

    def test_a_page_with_many_comments_is_read_at_once(self):
        # A pattern that could skip them in many ways took twice as long for each comment more: with 40, for days.
        page = self.scratch / "export"
        page.write_text("<!---->" * 40 + "<p>Doors</p>")
        self.assertIn("saved as export version 1", self.add(page))

    def test_one_bad_file_does_not_stop_the_others(self):
        broken = self.changed("requirements-v1.xlsx", "xl/worksheets/sheet1.xml", '<row r="4"', '<row r="four"')
        old_mac = self.scratch / "doors.csv"
        old_mac.write_bytes(b"Branch,Doors\rHarbour,12\r")
        locked = self.copy("meeting.txt", "locked.txt")
        locked.chmod(0)
        status, said = run("add", self.project, broken, locked, old_mac, "--origin", "email")
        self.assertEqual(status, 0 if os.geteuid() == 0 else 1)  # root can read every file
        self.assertIn("The whole file: reading it failed (ValueError: ", said)
        self.assertIn("locked.txt: NOT SAVED. PermissionError" if status else "locked.txt: saved as", said)
        self.assertEqual([p.text for p in self.pieces("doors").values()], ["Branch | Doors", "Branch: Harbour\nDoors: 12"])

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
