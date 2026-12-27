"""One exported file to pieces. What a file is comes from its content: exports often carry another kind's name."""
from __future__ import annotations

import io
import os
import re
import zipfile
from pathlib import Path
from urllib.parse import unquote

from . import Problem, pdf, pictures, plain, sheets, web, word
from .pieces import Cutter, Piece, one_line

NOT_CONVERTED = "not converted"
_OLD = {".xls": ".xlsx", ".xlt": ".xlsx", ".doc": ".docx", ".dot": ".docx", ".ppt": ".pdf", ".rtf": ".docx", ".msg": ".pdf"}


def convert(path: Path, id_column: str = "", status_column: str = "") -> Cutter:
    """The file's pieces, and notes about what is not in them. A file that cannot be read gives one piece that says so."""
    cut = Cutter(id_column, status_column)
    try:
        _read(path, path.read_bytes(), cut)
    except Problem as problem:
        cut = Cutter()
        cut.notes = [f"The whole file: {problem}"]
    except RecursionError:
        cut = Cutter()
        cut.notes = ["The whole file: its parts are nested too deep to read."]
    except Exception as error:  # whatever is wrong with one document, it is saved, and the ones after it are too
        cut = Cutter()
        cut.notes = [f"The whole file: reading it failed ({type(error).__name__}: {one_line(str(error), 200)}). Save it anew or in another format, then add that."]
    if not cut.pieces:
        cut.note("The whole file: no text and no picture was found in it.") if not cut.notes else None
        cut.pieces = [Piece("This file is saved, but it could not be turned into pieces. " + cut.notes[0], {"kind": NOT_CONVERTED})]
    cut.done()
    return cut


def _read(path: Path, data: bytes, cut: Cutter) -> None:
    ending = path.suffix.lower()
    if not data:
        raise Problem("The file is empty.")
    if data.startswith(b"%PDF-") or (b"%PDF-" in data[:1024] and b"startxref" in data):
        return pdf.read(path, cut)
    if data[:4] == b"PK\x03\x04":
        return _zip(data, cut)
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        if "EncryptedPackage".encode("utf-16-le") in data:
            raise Problem("It is locked with a password. Save a copy without one and add that.")
        raise Problem(f"It is in an old Office format. Open it and save it as {_OLD.get(ending, '.docx, .xlsx or .pdf')}, then add that.")
    if pictures.kind(data):
        return cut.picture(data, path.name)
    if _is_message(data):
        return web.read_message(data, cut)
    text = _text(data, cut)
    head = text[:4096].lstrip("\ufeff \t\r\n")
    if head.startswith("{\\rtf"):
        raise Problem("It is an RTF file. Open it and save it as .docx, then add that.")
    if "urn:schemas-microsoft-com:office:spreadsheet" in head and head.startswith("<?xml"):
        raise Problem("It is an Excel file in the XML format of 2003. Open it and save it as .xlsx, then add that.")
    beside = _beside(path)
    if ending in (".html", ".htm", ".xhtml") or re.match(r"<(?:!doctype html|html|head|body|table|meta)\b", pictures.first_element(text[:65536])):
        return web.read(web.decode_html(data), cut, beside, sheet=ending in (".xls", ".xlsx"))
    if ending in (".md", ".markdown", ".mdown"):
        return plain.read_markdown(text, cut, beside)
    if ending in (".csv", ".tsv", ".tab"):
        return sheets.read_csv(text, cut)
    plain.read_text(text, cut)


def _is_message(data: bytes) -> bool:
    """A mail or a web archive. Each server puts its own lines above the one that says so, so all the header lines count."""
    if not re.match(rb"(?:[!-9;-~]+:.*\n(?:[ \t].*\n)*){2}", data):
        return False
    return bool(re.search(rb"^(?:content-type:\s*multipart/|mime-version:)", re.split(rb"\n\r?\n", data, maxsplit=1)[0], re.I | re.M))


def _zip(data: bytes, cut: Cutter) -> None:
    try:
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    except zipfile.BadZipFile as error:
        raise Problem(f"It is damaged: {error}.")
    folders = {name.split("/")[0].lower() for name in names}
    if "xl/workbook.bin" in names:
        raise Problem("It is a binary Excel file (.xlsb). Open it and save it as .xlsx, then add that.")
    if "word" in folders:
        return word.read(data, cut)
    if "xl" in folders:
        return sheets.read_excel(data, cut)
    if "ppt" in folders:
        raise Problem("It is a PowerPoint file. Save it as a PDF, then add that.")
    if "mimetype" in names:
        raise Problem("It is an OpenDocument or e-book file. Save it as .docx, .xlsx or .pdf, then add that.")
    raise Problem("It is a zip file. Unpack it and add the files in it.")


def _text(data: bytes, cut: Cutter) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if b"\0" in data[:65536]:
        raise Problem("This kind of file is not known. Export it as Word, PDF, HTML, Excel, CSV, Markdown or text, then add that.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if not re.search(rb"charset=", data[:4096], re.I):
            cut.note("The file does not say how its letters are stored. They were read as Windows-1252; look at words with accents.")
        return data.decode("cp1252", "replace")


def _beside(path: Path):
    """Gives a picture's bytes for the address in the page, when the picture lies in the page's own folder.

    A page can name any address. Only a real picture inside that folder is read: never the network, never a link
    that leads out, never a file that is not a picture.
    """
    folder = os.path.realpath(path.parent)

    def picture(address: str) -> bytes | None:
        if address.startswith("data:"):
            return web.data_picture(address)
        address = unquote(address.split("#")[0].split("?")[0])
        if not address or "\0" in address or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:|[/\\]", address):
            return None
        wanted = os.path.normpath(os.path.join(folder, address))
        if not wanted.startswith(folder + os.sep) or os.path.realpath(wanted) != wanted or not os.path.isfile(wanted):
            return None
        data = Path(wanted).read_bytes()
        return data if pictures.kind(data) else None

    return picture
