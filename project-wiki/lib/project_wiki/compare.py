"""Two versions of one document: which pieces are the same, changed, added or removed.

A piece keeps its number for as long as it can be recognised, so a page that points at p12 still points at the same
sentence when a paragraph is put in above it. A number is never used again for another piece.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .pieces import BOOKKEEPING, Piece

ALIKE = 0.6  # below this share in common, two texts are two pieces and not one that changed
_LONG = 12  # from this many words on, words are compared and not letters, which is as exact there and much faster
# Comparing letters is slow. Where more pairs than this stand in one gap, a piece is only compared with those near its place.
_MOST_PAIRS = 40_000


@dataclass
class Changes:
    added: list[Piece] = field(default_factory=list)
    changed: list[tuple[Piece, Piece, list[str]]] = field(default_factory=list)  # before, now, what differs
    removed: list[Piece] = field(default_factory=list)
    ignored: set[str] = field(default_factory=set)  # names of columns that an export fills in anew

    def __bool__(self) -> bool:
        return bool(self.added or self.changed or self.removed)


def compare(old: list[Piece], new: list[Piece], highest: int) -> tuple[Changes, int]:
    """Give each new piece its number, and say what changed. Returns the highest number ever used too."""
    pairs = _match(old, new)
    changes = Changes()
    title_old, title_new = _title(old), _title(new)
    for j, piece in enumerate(new):
        if j not in pairs:
            highest += 1
            piece.n = highest
            changes.added.append(piece)
            continue
        before = old[pairs[j]]
        piece.n = before.n
        what = _differs(before, piece, title_old, title_new, changes.ignored)
        if what:
            changes.changed.append((before, piece, what))
    kept = set(pairs.values())
    changes.removed = [piece for i, piece in enumerate(old) if i not in kept]
    return changes, highest


def words(text: str) -> str:
    """The text for comparing: another export of the same words can have other quotation marks, dashes and spaces."""
    for signs, sign in (("\u2018\u2019\u201a\u2032", "'"), ("\u201c\u201d\u201e\u2033", '"'), ("\u2010\u2011\u2012\u2013\u2014", "-")):
        text = re.sub(f"[{signs}]", sign, text)
    return " ".join(text.replace("\u2026", "...").split())


def same(piece: Piece) -> tuple:
    """Two pieces with an equal key say the same."""
    if piece.get("fingerprint"):
        return ("picture", piece.get("fingerprint"))
    return (piece.get("kind"), _content(piece)[0])


def _content(piece: Piece) -> tuple[str, set[str]]:
    """The words that count, and the names of the lines left out of them."""
    if piece.get("kind") == "heading":
        return words(_unnumbered(piece.text)), set()
    if not piece.get("row"):
        return words(piece.text), set()
    kept, ignored = [], set()
    for line in piece.text.split("\n"):
        name = line.split(":", 1)[0].strip()
        if ":" in line and name.casefold() in BOOKKEEPING:
            ignored.add(name)
        else:
            kept.append(line)
    return words("\n".join(kept)), ignored


def _unnumbered(heading: str) -> str:
    return re.sub(r"^(?:\d+(?:\.\d+)*[.)]?|[A-Z][.)])\s+", "", heading)


def _title(pieces: list[Piece]) -> str:
    """The first heading, when everything else stands under it. It often holds the version or the date."""
    first = next((p for p in pieces if p.get("kind") == "heading"), None)
    if first is None or first.get("at"):
        return ""
    others = [p for p in pieces if p.get("kind") == "heading" and p is not first]
    return first.text if others and all(p.get("at") for p in others) else ""


def _place(piece: Piece, title: str) -> str:
    parts = piece.get("at").split(" > ") if piece.get("at") else []
    if title and parts and title.startswith(parts[0].rstrip("…")):
        parts = parts[1:]
    return words(" > ".join(_unnumbered(part) for part in parts))


def _differs(before: Piece, now: Piece, title_old: str, title_new: str, ignored: set[str]) -> list[str]:
    what = []
    if before.get("fingerprint") != now.get("fingerprint"):
        what.append("picture")
    (text_before, out_before), (text_now, out_now) = _content(before), _content(now)
    if words(before.text) != words(now.text):
        ignored |= out_before | out_now
    if text_before != text_now:
        # A row says its status in its text too. When nothing else differs, "status" says it all.
        lines = [line for pair in zip((before, now), differing_lines(before, now)) for line in pair[1] if not line.endswith(f": {pair[0].get('status')}")]
        if lines or before.get("status") == now.get("status"):
            what.append("text")
    for name in ("status", "id", "hidden"):
        if before.get(name) != now.get(name):
            what.append(name)
    if _place(before, title_old) != _place(now, title_new):
        what.append("section")
    return what


def differing_lines(before: Piece, now: Piece) -> tuple[list[str], list[str]]:
    """The lines only one of the two has, without the columns that an export fills in anew. One-line pieces come whole."""
    def lines(piece: Piece) -> list[str]:
        return [line for line in piece.text.split("\n") if not (piece.get("row") and line.split(":", 1)[0].strip().casefold() in BOOKKEEPING)]

    old, new = lines(before), lines(now)
    if len(old) < 2 or len(new) < 2:
        return old, new
    others_old, others_new = {words(line) for line in old}, {words(line) for line in new}
    return [line for line in old if words(line) not in others_new], [line for line in new if words(line) not in others_old]


def _match(old: list[Piece], new: list[Piece]) -> dict[int, int]:
    """New position → old position."""
    pairs: dict[int, int] = {}

    def single(pieces: list[Piece]) -> dict[str, int]:
        count = Counter(p.get("id") for p in pieces)
        return {p.get("id"): i for i, p in enumerate(pieces) if p.get("id") and count[p.get("id")] == 1}

    ids_old, ids_new = single(old), single(new)
    pairs.update({j: ids_old[own] for own, j in ids_new.items() if own in ids_old})
    keys_old, keys_new = [same(p) for p in old], [same(p) for p in new]
    left_old = [i for i in range(len(old)) if i not in set(pairs.values())]
    left_new = [j for j in range(len(new)) if j not in pairs]
    numbers = {key: n for n, key in enumerate(dict.fromkeys(keys_old + keys_new))}
    matcher = SequenceMatcher(None, [numbers[keys_old[i]] for i in left_old], [numbers[keys_new[j]] for j in left_new], autojunk=False)
    for i, j, size in matcher.get_matching_blocks():
        pairs.update({left_new[j + k]: left_old[i + k] for k in range(size)})

    taken = set(pairs.values())
    moved = defaultdict(list)
    for i in range(len(old)):
        if i not in taken:
            moved[keys_old[i]].append(i)
    for j in range(len(new)):
        # A piece with an ID of its own that is not in the other version is another requirement, whatever it says.
        if j not in pairs and moved[keys_new[j]] and not new[j].get("id"):
            pairs[j] = moved[keys_new[j]].pop(0)

    for olds, news in _gaps(pairs, len(old), len(new)):
        _pair_alike(old, new, olds, news, pairs)
    return pairs


def _gaps(pairs: dict[int, int], count_old: int, count_new: int):
    """The unmatched pieces, in groups that stand between the same matched neighbours."""
    taken = set(pairs.values())
    groups: dict[int, tuple[list[int], list[int]]] = defaultdict(lambda: ([], []))
    after = -1
    for i in range(count_old):
        if i in taken:
            after = i
        else:
            groups[after][0].append(i)
    after = -1
    for j in range(count_new):
        if j in pairs:
            after = pairs[j]
        else:
            groups[after][1].append(j)
    return [group for group in groups.values() if group[0] and group[1]]


def _pair_alike(old, new, olds: list[int], news: list[int], pairs: dict[int, int]) -> None:
    found = []
    every = len(olds) * len(news) <= _MOST_PAIRS
    text_old, text_new = {i: words(old[i].text) for i in olds}, {j: words(new[j].text) for j in news}
    each_old, each_new = {i: set(t.split()) for i, t in text_old.items()}, {j: set(t.split()) for j, t in text_new.items()}
    for a, i in enumerate(olds):
        near = range(len(news)) if every else range(max(0, a - 5), min(len(news), a + 6))
        for b in near:
            j = news[b]
            before, now = old[i], new[j]
            if before.get("kind") != now.get("kind") or (before.get("id") and now.get("id") and before.get("id") != now.get("id")):
                continue
            fewer = min(len(each_old[i]), len(each_new[j]))
            if fewer >= 4 and len(each_old[i] & each_new[j]) < 0.25 * fewer:
                continue
            one, two = (text_old[i].split(), text_new[j].split()) if fewer >= _LONG else (text_old[i], text_new[j])
            matcher = SequenceMatcher(None, one, two, autojunk=False)
            if matcher.real_quick_ratio() >= ALIKE and matcher.quick_ratio() >= ALIKE:
                ratio = matcher.ratio()
                if ratio >= ALIKE:
                    found.append((ratio, -abs(a - b), i, j))
    used_old, used_new = set(), set()
    for _, _, i, j in sorted(found, reverse=True):
        if i not in used_old and j not in used_new:
            used_old.add(i)
            used_new.add(j)
            pairs[j] = i
    # A heading with other words in the same place is that heading renamed: what stands under it did not move.
    for kind in ("heading", "picture"):
        left_old = [i for i in olds if i not in used_old and old[i].get("kind") == kind]
        left_new = [j for j in news if j not in used_new and new[j].get("kind") == kind]
        if len(left_old) == len(left_new):
            pairs.update(zip(left_new, left_old))
