"""Writes version 1 or 2 of the invented requirements document as a flat OpenDocument file.

LibreOffice then turns it into the Word file the tests read, so no part of the plugin made it. See ../README.md.
"""
import base64
import pathlib
import sys

VERSION = int(sys.argv[1])
PICTURE = base64.b64encode((pathlib.Path(__file__).parent.parent / "door-screen.png").read_bytes()).decode()


def old_new(old, new):
    return new if VERSION == 2 else old


def h(level, text):
    return f'<text:h text:style-name="Heading_20_{level}" text:outline-level="{level}">{text}</text:h>'


def p(text, style="Standard"):
    return f'<text:p text:style-name="{style}">{text}</text:p>'


def table(name, columns, rows):
    return f'<table:table table:name="{name}"><table:table-column table:number-columns-repeated="{columns}"/>{rows}</table:table>'


def cell(text, extra=""):
    return f'<table:table-cell office:value-type="string"{extra}>{p(text)}</table:table-cell>'


times = (
    "<table:table-header-rows><table:table-row>" + cell("Branch") + cell("Locker size") + cell("Doors") + "</table:table-row></table:table-header-rows>"
    "<table:table-row>" + cell("Elm Street", ' table:number-rows-spanned="2"') + cell("Small") + cell(old_new("24", "18")) + "</table:table-row>"
    "<table:table-row><table:covered-table-cell/>" + cell("Large") + cell("6") + "</table:table-row>"
    "<table:table-row>" + cell("Harbour") + cell("Small") + cell("12") + "</table:table-row>"
)
record = "".join(
    "<table:table-row>" + cell(k) + cell(v) + "</table:table-row>"
    for k, v in (("ID", "LOCK-REQ-31"), ("Name", "Pickup by a second person"), ("Status", old_new("Draft", "Approved")), ("Description", "A borrower can let one other person collect the item."))
)

body = [
    p("Pickup lockers: product requirements", "Title"),
    p(old_new("Version 0.3, for review by the branches.", "Version 0.4, after the branch review.")),
    h(1, "Goal"),
    p("Borrowers collect reserved items from a locker at any hour, without staff."),
    # Version 2 moves this paragraph under a heading of its own, which gives every later heading another number.
    *([h(1, "Where")] if VERSION == 2 else []),
    p("The pilot runs at two branches.<text:note text:id=\"ftn1\" text:note-class=\"footnote\"><text:note-citation>1</text:note-citation><text:note-body>"
      + p("Elm Street and Harbour, chosen because their doors open at night.", "Footnote") + "</text:note-body></text:note>"),
    h(1, "Reservations"),
    h(2, "Holding time"),
    p(old_new("REQ-1: The library keeps an item in the locker for 72 hours.", "REQ-1: The library keeps an item in the locker for 48 hours.")),
    p('REQ-2: The pickup code stops working <text:span text:style-name="Struck">one hour</text:span> ten minutes after collection.'
      '<office:annotation office:name="c1"><dc:creator>Dana Reyes</dc:creator><dc:date>2026-03-02T10:00:00</dc:date>' + p("Does the code service know when the door closed?") + "</office:annotation>"),
    p('REQ-3: Staff see every locker that holds an item for too long.<text:change text:change-id="d1"/>'),
    *([] if VERSION == 2 else [p("REQ-4: The borrower gets one reminder, a day before the holding time ends.")]),
    *([p("REQ-5: A borrower can extend the holding time once, by 24 hours.")] if VERSION == 2 else []),
    h(2, "Doors"),
    table("Doors", 3, times),
    p(""),
    h(1, "Pickup"),
    p("The door screen shows the steps:"),
    p('<draw:frame draw:name="screen" text:anchor-type="as-char" svg:width="8cm" svg:height="5cm"><draw:image><office:binary-data>'
      + PICTURE + "</office:binary-data></draw:image><svg:desc>The door screen asks for a six-digit code</svg:desc></draw:frame>"),
    '<text:list text:style-name="Steps">' + "".join(f"<text:list-item>{p(t)}</text:list-item>" for t in ("Type the code.", "Open the door.", "Take the item and close the door.")) + "</text:list>",
    table("Record", 2, record),
    p('<text:span text:style-name="Hidden">Internal: the supplier has not confirmed the price.</text:span>'),
    p('<draw:frame draw:name="box" text:anchor-type="paragraph" svg:width="7cm" svg:height="2cm"><draw:text-box>'
      + p("Lockers stay locked when the network is down.") + "</draw:text-box></draw:frame>"),
    h(1, old_new("Release 1", "Later")),
    p("Items larger than the large door are collected at the desk."),
    h(1, "Open points"),
    p("Who tells the borrower when a door does not open?"),
]

print(f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.text">
<office:meta><dc:title>Pickup lockers: product requirements</dc:title><meta:creation-date>2026-02-20T09:00:00</meta:creation-date><dc:date>{old_new("2026-03-02", "2026-03-16")}T09:00:00</dc:date></office:meta>
<office:styles>
<style:style style:name="Standard" style:family="paragraph" style:class="text"/>
<style:style style:name="Title" style:family="paragraph" style:parent-style-name="Standard" style:class="chapter"/>
<style:style style:name="Footnote" style:family="paragraph" style:parent-style-name="Standard"/>
<style:style style:name="Heading_20_1" style:display-name="Heading 1" style:family="paragraph" style:parent-style-name="Standard" style:default-outline-level="1"/>
<style:style style:name="Heading_20_2" style:display-name="Heading 2" style:family="paragraph" style:parent-style-name="Standard" style:default-outline-level="2"/>
<text:outline-style style:name="Outline"><text:outline-level-style text:level="1" style:num-format="1"><style:list-level-properties text:list-level-position-and-space-mode="label-alignment"><style:list-level-label-alignment text:label-followed-by="space"/></style:list-level-properties></text:outline-level-style><text:outline-level-style text:level="2" style:num-format="1" text:display-levels="2"><style:list-level-properties text:list-level-position-and-space-mode="label-alignment"><style:list-level-label-alignment text:label-followed-by="space"/></style:list-level-properties></text:outline-level-style></text:outline-style>
</office:styles>
<office:automatic-styles>
<style:style style:name="Struck" style:family="text"><style:text-properties style:text-line-through-style="solid" style:text-line-through-type="single"/></style:style>
<style:style style:name="Hidden" style:family="text"><style:text-properties text:display="none"/></style:style>
<text:list-style style:name="Steps"><text:list-level-style-number text:level="1" style:num-format="a" style:num-suffix=")"><style:list-level-properties text:list-level-position-and-space-mode="label-alignment"><style:list-level-label-alignment text:label-followed-by="space"/></style:list-level-properties></text:list-level-style-number></text:list-style>
<style:page-layout style:name="pm1"><style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm" fo:margin="2cm"/><style:footer-style/></style:page-layout>
</office:automatic-styles>
<office:master-styles><style:master-page style:name="Standard" style:page-layout-name="pm1"><style:footer>{p("Draft for the branches, not for publication")}</style:footer></style:master-page></office:master-styles>
<office:body><office:text>
<text:tracked-changes><text:changed-region xml:id="d1" text:id="d1"><text:deletion><office:change-info><dc:creator>Dana Reyes</dc:creator><dc:date>2026-03-01T09:00:00</dc:date></office:change-info>{p(" They also see the borrower's name.")}</text:deletion></text:changed-region></text:tracked-changes>
{"".join(body)}
</office:text></office:body></office:document>""")
