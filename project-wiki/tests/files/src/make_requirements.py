"""Writes the invented requirements list as flat LibreOffice sheets, version 1 and 2. See ../README.md."""
import sys
from pathlib import Path
from xml.sax.saxutils import escape

NAMES = ["ID", "Name", "Description", "Status", "Release", "Modified Date", "Tested"]
VERSION_1 = [
    ["LOCK-SYS-101", "Make a code", "The system shall make a six-digit pickup code for each reservation.", "Approved", "Pilot", "2026-02-20", 1.0],
    ["LOCK-SYS-102", "Keep a code", "A door shall accept a stored code for 6 hours without the network.", "Draft", "Pilot", "2026-02-27", 0.0],
    ["LOCK-SYS-103", "Close a door", "A door shall report that it is closed within 5 seconds.\nThe report names the branch and the door.", "Approved", "Pilot", "2026-02-20", 0.25],
    ["LOCK-SYS-104", "Read a card", "The screen shall read a library card.", "Rejected", "Later", "2026-01-12", 0.0],
    ["LOCK-SYS-105", "Count free doors", "The system shall count the free doors of each size.", "Draft", "Later", "2026-02-02", 0.0],
]
# 101 is only exported again, 102 gets a status, 103 other words, 104 is gone, 106 is new.
VERSION_2 = [
    ["LOCK-SYS-101", "Make a code", "The system shall make a six-digit pickup code for each reservation.", "Approved", "Pilot", "2026-03-14", 1.0],
    ["LOCK-SYS-102", "Keep a code", "A door shall accept a stored code for 6 hours without the network.", "Approved", "Pilot", "2026-03-14", 0.0],
    ["LOCK-SYS-103", "Close a door", "A door shall report that it is closed within 2 seconds.\nThe report names the branch and the door.", "Approved", "Pilot", "2026-03-14", 0.25],
    ["LOCK-SYS-106", "Open every door", "Staff shall open every door with one key after a power cut.", "Draft", "Pilot", "2026-03-13", 0.0],
    ["LOCK-SYS-105", "Count free doors", "The system shall count the free doors of each size.", "Draft", "Later", "2026-02-02", 0.0],
]


def cell(value, note="", rows=0) -> str:
    more = f'<office:annotation><dc:creator>Dana Reyes</dc:creator><text:p>{escape(note)}</text:p></office:annotation>' if note else ""
    span = f' table:number-rows-spanned="{rows}" table:number-columns-spanned="1"' if rows else ""
    if isinstance(value, float):
        return f'<table:table-cell table:style-name="percent"{span} office:value-type="percentage" office:value="{value}">{more}<text:p>{value:.0%}</text:p></table:table-cell>'
    if value[:4].isdigit() and len(value) == 10:
        return f'<table:table-cell table:style-name="day"{span} office:value-type="date" office:date-value="{value}">{more}<text:p>{value}</text:p></table:table-cell>'
    lines = "".join(f"<text:p>{escape(line)}</text:p>" for line in value.split("\n"))
    return f'<table:table-cell{span} office:value-type="string">{more}{lines}</table:table-cell>'


def sheet(name, rows, hidden=False) -> str:
    return f'<table:table table:name="{name}"{" table:style-name=" + chr(34) + "hidden" + chr(34) if hidden else ""}>{"".join(rows)}</table:table>'


def book(version: str, day: str, items) -> str:
    rows = [f'<table:table-row>{cell("Pickup lockers: system requirements")}</table:table-row>',
            f'<table:table-row>{cell("Filter: Release is Pilot or Later")}</table:table-row>', "<table:table-row><table:table-cell/></table:table-row>",
            f'<table:table-row>{"".join(cell(n) for n in NAMES)}</table:table-row>']
    for item in items:
        note = "Is this enough for a long power cut?" if item[0] == "LOCK-SYS-102" else ""
        hide = ' table:visibility="collapse"' if item[0] == "LOCK-SYS-105" else ""
        rows.append(f'<table:table-row{hide}>{"".join(cell(v, note if i == 2 else "") for i, v in enumerate(item))}</table:table-row>')
    doors = [f'<table:table-row>{"".join(cell(n) for n in ("Branch", "Door size", "Doors"))}</table:table-row>',
             f'<table:table-row>{cell("Harbour", rows=2)}{cell("Small")}{cell("12")}</table:table-row>',
             f'<table:table-row><table:covered-table-cell/>{cell("Large")}{cell("4")}</table:table-row>']
    old = [f'<table:table-row>{cell("Old idea: a locker in the train station")}</table:table-row>']
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" xmlns:number="urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.spreadsheet">
<office:meta><dc:title>Pickup lockers: system requirements {version}</dc:title><meta:creation-date>2026-02-20T09:00:00</meta:creation-date><dc:date>{day}T16:20:00</dc:date></office:meta>
<office:automatic-styles>
<number:percentage-style style:name="p"><number:number number:decimal-places="0" number:min-integer-digits="1"/><number:text>%</number:text></number:percentage-style>
<number:date-style style:name="d"><number:year number:style="long"/><number:text>-</number:text><number:month number:style="long"/><number:text>-</number:text><number:day number:style="long"/></number:date-style>
<style:style style:name="percent" style:family="table-cell" style:data-style-name="p"/><style:style style:name="day" style:family="table-cell" style:data-style-name="d"/>
<style:style style:name="hidden" style:family="table"><style:table-properties table:display="false"/></style:style>
</office:automatic-styles>
<office:body><office:spreadsheet>{sheet("Requirements", rows)}{sheet("Doors", doors)}{sheet("Old", old, True)}</office:spreadsheet></office:body></office:document>'''


if __name__ == "__main__":
    out = Path(sys.argv[1])
    (out / "requirements-v1.fods").write_text(book("0.3", "2026-03-02", VERSION_1))
    (out / "requirements-v2.fods").write_text(book("0.4", "2026-03-16", VERSION_2))
