"""Pictures: told apart from other files by their bytes, since an export can give them any name."""
from __future__ import annotations

_STARTS = (
    (b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"),
    (b"II*\x00", "tiff"), (b"MM\x00*", "tiff"), (b"\xd7\xcd\xc6\x9a", "wmf"),
)


def kind(data: bytes) -> str:
    """The file name ending that fits these bytes, or "" when they are not a picture."""
    for start, name in _STARTS:
        if data.startswith(start):
            return name
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:12] in (b"ftypavif", b"ftypheic", b"ftypheix", b"ftypmif1"):
        return "avif" if data[8:12] == b"avif" else "heic"
    if data[:4] == b"\x01\x00\x00\x00" and data[40:44] == b" EMF":
        return "emf"
    # Two letters are not enough: a list of parts can begin with "BMS_ID". The size of the second header tells.
    if data[:2] == b"BM" and int.from_bytes(data[14:18], "little") in (12, 40, 52, 56, 64, 108, 124):
        return "bmp"
    if data[:200].lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"<" and first_element(data[:65536].decode("utf-8", "replace")).startswith("<svg"):
        return "svg"
    return ""


def first_element(text: str) -> str:
    """The text from its first element on, in small letters, without the comments and XML lines before it.

    A pattern that skips any number of comments takes twice as long for each one more, so they are cut off one by one.
    """
    text = text.lstrip("\ufeff \t\r\n").lower()
    while True:
        ending = next((end for start, end in (("<!--", "-->"), ("<?xml", "?>"), ("<!doctype svg", "]>" if "[" in text.split(">", 1)[0] else ">")) if text.startswith(start)), "")
        if not ending or ending not in text:
            return text
        text = text.split(ending, 1)[1].lstrip()
