"""The blast radius as text for a terminal. It holds the same facts as the JSON, grouped for reading;
long lists are cut short unless `full`, and each cut says how many rows it left out."""

import re
import textwrap
from collections import Counter, defaultdict

from explain_this.adapters.git import WORKTREE
from explain_this.adapters.roles import file_role
from explain_this.blast.model import (
    BlastRadius,
    Blind,
    Caller,
    FileUse,
    OutsideFile,
    OutsideFiles,
    Reach,
    Signature,
    SymbolRef,
)

_LIMIT = 20  # rows of one list shown without `full`
_WIDTH = 100
_VALUE = 60  # characters of a dependency's or setting's value shown; the JSON holds it whole
_SHA = re.compile(r"^[0-9a-f]{40}$")
_CALLER_ORDER = {"not updated": 0, "partly updated": 1, "updated": 2}


def _rev(rev: str | None) -> str:
    if rev is None:
        return "the empty tree"
    if rev == WORKTREE:
        return "the working tree"
    return rev[:8] if _SHA.match(rev) else rev


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n if n else 'no'} {one if n == 1 else many or one + 's'}"


def _cut(rows: list[str], full: bool, indent: str) -> list[str]:
    if full or len(rows) <= _LIMIT:
        return rows
    return [*rows[:_LIMIT], f"{indent}... and {len(rows) - _LIMIT} more (--full lists them)"]


def _lines(lines: list[int]) -> str:
    if not lines:
        return ""
    shown = ", ".join(str(n) for n in lines[:8]) + (f" and {len(lines) - 8} more" if len(lines) > 8 else "")
    return f"{'line' if len(lines) == 1 else 'lines'} {shown}"


def _at(ref: SymbolRef) -> str:
    return f"{ref.name} ({ref.path}:{ref.line})"


def _wrap(text: str, indent: str) -> list[str]:
    return textwrap.wrap(text, _WIDTH, initial_indent=indent, subsequent_indent=indent)


# -- unchanged code that uses what changed ------------------------------------------------------------
def _uses(f: OutsideFile) -> list[str]:
    """One row per (kind of use, changed definition), its lines gathered from every user in the file."""
    lines: dict[tuple[str, str], list[int]] = defaultdict(list)
    refs: dict[str, SymbolRef] = {}
    for use in f.uses:
        lines[use.edge, use.target.key] += use.lines
        refs[use.target.key] = use.target
    return [
        f"      {edge:<10}  {_at(refs[key])}  {_lines(sorted(set(found)))}".rstrip()
        for (edge, key), found in lines.items()
    ]


def _names(f: OutsideFile) -> str:
    names = list(dict.fromkeys(use.target.name for use in f.uses))
    return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")


def _file_rows(files: list[OutsideFile], full: bool, detailed: bool) -> list[str]:
    if detailed or full:
        blocks = [[f"    {f.path}", *_uses(f)] for f in files]
        kept = blocks if full else blocks[:_LIMIT]
        rows = [row for block in kept for row in block]
        return rows + (
            [f"    ... and {len(blocks) - _LIMIT} more files (--full lists them)"] * (len(kept) < len(blocks))
        )
    return _cut([f"    {f.path}  uses {_names(f)}" for f in files], full, "    ")


def _group(label: str, group: OutsideFiles, full: bool) -> list[str]:
    head = f"  {label}: {_count(len(group.product), 'product file')}, {_count(len(group.tests), 'test file')}"
    return [
        head,
        *_file_rows(group.product, full, detailed=True),
        *_file_rows(group.tests, full, detailed=False),
    ]


def _inside(reaches: list[Reach], possible: bool) -> list[OutsideFile]:
    """Uses on untouched lines of files the change also edits, shaped like the unchanged files."""
    found: dict[str, list[FileUse]] = defaultdict(list)
    for reach in reaches:
        for use in reach.possible if possible else reach.certain:
            if use.file_changed:
                found[use.path].append(FileUse(target=reach.symbol, edge=use.edge, lines=use.lines))
    return [OutsideFile(path=p, role=file_role(p), uses=found[p]) for p in sorted(found)]


def _changed_files(result: BlastRadius, full: bool) -> list[str]:
    certain, possible = _inside(result.changed, False), _inside(result.changed, True)
    if not certain and not possible:
        return []
    head = (
        f"  In files the change also edits, on lines it left alone: {_count(len(certain), 'file')} certain, "
        f"{_count(len(possible), 'file')} possible"
    )
    if not full:
        return [head + " (--full lists them)"]
    rows = [head, *_file_rows(certain, full, detailed=True)]
    return [*rows, "    Possible:", *_file_rows(possible, full, detailed=True)] if possible else rows


def _outside(result: BlastRadius, full: bool) -> list[str]:
    return [
        "Unchanged code that uses what changed",
        *_group("Certain", result.outside_certain, full),
        *_group("Possible", result.outside_possible, full),
        *_changed_files(result, full),
    ]


# -- changed signatures -------------------------------------------------------------------------------
def _tidy(signature: str) -> str:
    return re.sub(r",?\s+\)", ")", re.sub(r"\(\s+", "(", signature))


def _callers(label: str, callers: list[Caller], full: bool) -> list[str]:
    if not callers:
        return [f"    {label} callers: none"]
    states = Counter(c.state for c in callers)
    counts = ", ".join(f"{states[s]} {s}" for s in _CALLER_ORDER if states[s])
    ordered = sorted(callers, key=lambda c: (_CALLER_ORDER[c.state], c.test, c.path))
    rows = [
        f"      {c.state:<14}  {c.path}:{(c.unchanged_lines or c.changed_lines or [0])[0]}"
        + (f"  in {c.symbol}" if c.symbol else "")
        for c in ordered
    ]
    return [f"    {label} callers: {counts}", *_cut(rows, full, "      ")]


def _side(label: str, signature: str) -> list[str]:
    return textwrap.wrap(
        _tidy(signature),
        _WIDTH,
        initial_indent=f"    {label:<8}",
        subsequent_indent=" " * 12,
        break_long_words=False,
        break_on_hyphens=False,
    )


def _signature(sig: Signature, full: bool) -> list[str]:
    return [
        f"  {_at(sig.symbol)}",
        *_side("before", sig.before),
        *_side("after", sig.after),
        *_callers("Certain", sig.certain, full),
        *_callers("Possible", sig.possible, full),
    ]


def _signatures(result: BlastRadius, full: bool) -> list[str]:
    rows = [row for sig in result.signatures for row in _signature(sig, full)]
    return [f"Changed signatures ({len(result.signatures)})", *(rows or ["  none"])]


# -- removed definitions ------------------------------------------------------------------------------
def _removed(result: BlastRadius, full: bool) -> list[str]:
    rows: list[str] = []
    for gone in result.removed:
        rows.append(f"  {gone.name}  {gone.kind}, was at {gone.path}:{gone.line}")
        if gone.still_named:
            rows.append("    the name is still used, matched by name only:")
            rows += _cut([f"      {site}" for site in gone.still_named], full, "      ")
        else:
            rows.append("    no use of the name is left")
    return [f"Removed definitions ({len(result.removed)})", *(rows or ["  none"])]


# -- dependencies, settings and the rest of the surface -----------------------------------------------
def _short(value: str | None) -> str:
    text = value or ""
    return text if len(text) <= _VALUE else text[: _VALUE - 3] + "..."


def _moved(change: str, before: str | None, after: str | None) -> str:
    if change == "added":
        return f" = {_short(after)}" if after else ""
    if change == "removed":
        return f" (was {_short(before)})" if before else ""
    return f": {_short(before)} -> {_short(after)}" if before is not None or after is not None else ""


def _by_file(rows: list[tuple[str, str]]) -> list[str]:
    out: list[str] = []
    for file in dict.fromkeys(f for f, _ in rows):
        out += [f"  {file}", *(f"    {row}" for f, row in rows if f == file)]
    return out


def _dependencies(result: BlastRadius, full: bool) -> list[str]:
    rows = [
        (d.file, f"{d.change:<8} {d.name}{_moved(d.change, d.before, d.after)}  [{d.group}]")
        for d in result.dependencies
    ]
    out = [f"Dependencies ({len(rows)})", *(_cut(_by_file(rows), full, "    ") or ["  none"])]
    return [*out, f"  Lock files changed: {', '.join(result.lock_files)}"] if result.lock_files else out


def _settings(result: BlastRadius, full: bool) -> list[str]:
    rows = [
        (s.file, f"{s.change:<8} {s.key}{_moved(s.change, s.before, s.after)}")
        if s.key is not None
        else (s.file, f"{s.change:<8} (this format is not compared key by key)")
        for s in result.settings
    ]
    return [f"Settings ({len(rows)})", *(_cut(_by_file(rows), full, "    ") or ["  none"])]


def _environment(result: BlastRadius, full: bool) -> list[str]:
    rows = [f"  {e.change:<8} {e.name}  read at {', '.join(e.sites)}" for e in result.environment]
    return [f"Environment variables ({len(rows)})", *(_cut(rows, full, "  ") or ["  none"])]


def _migrations(result: BlastRadius, full: bool) -> list[str]:
    rows = [f"  {m.change:<8} {m.path}" for m in result.migrations]
    return [f"Migrations ({len(rows)})", *(_cut(rows, full, "  ") or ["  none"])]


def _flags(result: BlastRadius, full: bool) -> list[str]:
    rows = [
        (f.file, f"{f.change:<8} {f.kind:<8} {f'{f.command} ' if f.command else ''}{f.name}")
        for f in result.flags
    ]
    return [f"Commands and flags ({len(rows)})", *(_cut(_by_file(rows), full, "    ") or ["  none"])]


# -- tests and limits ---------------------------------------------------------------------------------
def _untested(result: BlastRadius, full: bool) -> list[str]:
    found = result.untested
    total = found.reached + len(found.possibly_reached) + len(found.not_reached)
    return [
        "Changed code no test reaches",
        f"  {_count(total, 'changed product definition')} that can run:",
        f"  {found.reached} reached by a test through certain links",
        f"  {len(found.possibly_reached)} reached only through a possible link",
        *_cut([f"    {_at(ref)}" for ref in found.possibly_reached], full, "    "),
        f"  {len(found.not_reached)} reached by no test",
        *_cut([f"    {_at(ref)}" for ref in found.not_reached], full, "    "),
    ]


def _blind(note: Blind, full: bool) -> list[str]:
    return [
        f"  {note.what}",
        *_wrap(note.why, "    "),
        *_cut([f"      {e}" for e in note.examples], full, "      "),
    ]


def _cannot_see(result: BlastRadius, full: bool) -> list[str]:
    return ["What this cannot see", *(row for note in result.cannot_see for row in _blind(note, full))]


def _header(result: BlastRadius) -> list[str]:
    kinds = Counter(r.change for r in result.changed)
    changed = len(result.changed) - kinds["added"]
    return [
        f"Blast radius of {_rev(result.base)}..{_rev(result.head)}",
        f"{_count(result.files_changed, 'file')} changed: {_count(kinds['added'], 'definition')} added, "
        f"{changed} changed, {len(result.removed)} removed.",
        "Certain: the using file's own imports or scope say which definition a name is.",
        "Possible: only the name matches.",
    ]


_SECTIONS = (
    _outside,
    _signatures,
    _removed,
    _dependencies,
    _settings,
    _environment,
    _migrations,
    _flags,
    _untested,
    _cannot_see,
)


def render(result: BlastRadius, full: bool = False) -> str:
    blocks = [_header(result), *(section(result, full) for section in _SECTIONS)]
    return "\n\n".join("\n".join(block) for block in blocks) + "\n"
