"""What Word and Excel files share: a zip of XML parts that name each other."""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from xml.etree import ElementTree

from . import Problem

# A file that unpacks to more than this is refused: a few kilobytes of zip can unpack to fill a disk.
MOST_BYTES = 1024 * 1024 * 1024


class Package:
    def __init__(self, data: bytes):
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as error:
            raise Problem(f"The file is damaged: {error}.")
        self.names = {name.lower(): name for name in self.zip.namelist()}
        if sum(info.file_size for info in self.zip.infolist()) > MOST_BYTES:
            raise Problem("The file unpacks to more than 1 GB.")

    def __contains__(self, name: str) -> bool:
        return name.lower() in self.names

    def bytes(self, name: str) -> bytes:
        try:
            return self.zip.read(self.names[name.lower()])
        except (KeyError, zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as error:
            raise Problem(f"The file is damaged: its part {name} cannot be read ({error}).")

    def xml(self, name: str):
        """A part's root element, or None when the file has no such part."""
        if name not in self:
            return None
        data = self.bytes(name)
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            data = re.sub(r"^\ufeff?<\?xml[^>]*\?>", "", data.decode("utf-16", "replace")).encode()
        # Office files never declare a document type. One that does can define words that grow without end.
        if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise Problem(f"The file's part {name} declares a document type, which Office files never do. It was not read.")
        try:
            return ElementTree.fromstring(data)
        except ElementTree.ParseError as error:
            raise Problem(f"The file is damaged: its part {name} is not valid XML ({error}).")

    def relations(self, name: str) -> dict[str, tuple[str, str]]:
        """id → (last word of the type, the part it names) for the parts and addresses that part `name` uses."""
        folder, base = posixpath.split(name)
        root = self.xml(f"{folder}/_rels/{base}.rels" if folder else f"_rels/{base}.rels")
        out = {}
        for rel in root if root is not None else ():
            target = rel.get("Target", "")
            if rel.get("TargetMode") != "External":
                target = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(folder, target))
            out[rel.get("Id", "")] = (rel.get("Type", "").rsplit("/", 1)[-1], target)
        return out

    def part(self, kind: str, fallback: str) -> str:
        """The main part: the root relation of this kind, or the usual name."""
        for found, target in self.relations("").values():
            if found == kind:
                return target
        return fallback

    def own_facts(self) -> tuple[str, str]:
        """The title and the date of last change that the file holds about itself."""
        root = self.xml("docProps/core.xml")
        title = date = ""
        for el in root if root is not None else ():
            name = local(el.tag)
            if name == "title":
                title = (el.text or "").strip()
            elif name == "modified" or (name == "created" and not date):
                date = (el.text or "")[:10]
        return title, date if re.fullmatch(r"\d{4}-\d\d-\d\d", date) else ""


def local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def attr(el, name: str) -> str:
    """An attribute by its name without the namespace: files in the strict format use other namespaces."""
    for key, value in el.attrib.items():
        if local(key) == name:
            return value
    return ""
