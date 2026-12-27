"""The command line. Exit status: 0 done, 1 the check found problems or a file was not saved, 2 it could not be done."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from . import VERSION, Problem, pages
from .check import Result, _Sources, check, check_page
from .pieces import Piece, ranges, read_ranges, tidy
from .wiki import ON_DISK, Saved, Wiki, changes_text, count_of, new, read, write

MOST_LETTERS = 24_000  # Claude Code cuts a command's output at 30,000


def main() -> int:
    args = _arguments().parse_args()
    try:
        return args.run(args) or 0
    except Problem as problem:
        print(f"project-wiki: {problem}", file=sys.stderr)
        return 2


def run_list(args) -> int:
    root = Path(args.root).expanduser()
    if not root.is_dir():
        print(f"{root} does not exist yet: no projects.")
        return 0
    found = sorted(p.parent for p in root.glob("*/HUB.md"))
    for folder in found:
        wiki = Wiki(folder)
        facts = pages.properties(read(folder / "HUB.md"))
        title = re.search(r"^# (.+)$", read(folder / "HUB.md"), re.M)
        log = [line[2:] for line in read(folder / "timeline.md").splitlines() if line.startswith("- ")] if (folder / "timeline.md").is_file() else []
        step = re.search(r"next step:?\**:?\s*(.+)", read(folder / "STATUS.md"), re.I) if (folder / "STATUS.md").is_file() else None
        marked = [wiki.name(p) for p in wiki.user_pages() if pages.properties(read(p)).get("check_again")]
        applies = facts.get("applies_to") or []
        print(f"{folder.name}: {title[1] if title else folder.name}\n  folder: {folder}\n  about: {facts.get('description', '')}")
        if applies:
            print(f"  applies to: {', '.join(applies) if isinstance(applies, list) else applies}")
        documents = [f"{doc} (version {v[-1].number}, {v[-1].facts.get('read_state', '')})" for doc, v in wiki.versions().items()]
        print(f"  documents: {', '.join(documents) or 'none'}")
        if marked:
            print(f"  to check again: {', '.join(marked)}")
        print(f"  last: {log[-1] if log else 'nothing logged'}\n  next: {step[1] if step else 'STATUS.md names no next step'}\n")
    print(f"{count_of(len(found), 'project')} in {root}" + ("" if found else ": no projects yet."))
    notes = root / "notes" / "code.md"
    print(f"Notes on this computer's code tools: {notes if notes.is_file() else 'none yet'}")
    return 0


def run_new(args) -> int:
    folder, warnings = new(Path(args.root), args.name, args.title, args.about, args.applies_to or [])
    print(f"Made {folder}")
    for warning in warnings:
        print(f"Warning: {warning}")
    return 0


def run_add(args) -> int:
    wiki = Wiki(Path(args.project))
    if len(args.files) > 1 and any((args.doc, args.replaces, args.title, args.url, args.date, args.their_version)):
        raise Problem("--doc, --replaces, --title, --url, --date and --their-version are about one file. Add that file on its own.")
    failed = 0
    with wiki.alone():
        for file in args.files:
            try:
                saved = wiki.add(Path(file), args.origin, doc=args.doc, replaces=args.replaces, another=args.new, title=args.title, url=args.url, day=args.date,
                                 version_name=args.their_version, id_column=args.id_column, status_column=args.status_column)
            except Exception as error:  # the files after it are saved all the same
                failed += 1
                print(f"{Path(file).name}: NOT SAVED. {error if isinstance(error, Problem) else f'{type(error).__name__}: {error}'}\n")
                continue
            _tell(saved)
    return 1 if failed else 0


def _tell(saved: Saved) -> None:
    if saved.already:
        print(f"{saved.file}: saved already, as {saved.doc} version {saved.version}." + ("" if saved.corrected else " Nothing changed."))
        _tell_facts(saved)
        if saved.kept:
            print(f"  Converting it again now would change or drop {saved.kept}. Pages can rest on these, so the saved pieces stay as they are. "
                  f"If you want the new ones, export the document anew and add that with --replaces {saved.doc}.")
        print("\n".join(f"  Still not converted: {note}" for note in saved.notes))
        return
    how = f"saved already, as {saved.doc} version {saved.version}, and converted again now" if saved.again else f"saved as {saved.doc} version {saved.version}"
    print(f"{saved.file}: {how}: {count_of(saved.count, 'piece')}, in pieces/{saved.doc}.md")
    _tell_facts(saved)
    print(f"  Dated {saved.date} ({saved.date_from})." + (" If the document says another date, add the file again with --date." if saved.date_from == ON_DISK else ""))
    if saved.notes:
        print("  Not converted:")
        print("\n".join(f"  - {note}" for note in saved.notes))
    if saved.changes is not None:
        print(f"  Changed since version {saved.version - 1}:\n")
        shown = "\n".join(line for line in changes_text(saved.doc, saved.version, saved.changes))
        print(shown if len(shown) < MOST_LETTERS else shown[:MOST_LETTERS].rsplit("\n", 1)[0] + "\n(cut off here; the version's page under sources/ has the whole list)")
        if not saved.marked:
            print("No page points at a piece that changed or is gone.")
    if saved.marked:
        print("Marked check_again, because they point at pieces that changed or are gone:")
        print("\n".join(f"- {page}: {', '.join(numbers)}" for page, numbers in saved.marked.items()))
    print()


def _tell_facts(saved: Saved) -> None:
    for what in saved.corrected:
        print(f"  Corrected {what}")
    for warning in saved.warnings:
        print(f"  Warning: {warning}")


def _shown(piece: Piece, unread: bool = False) -> str:
    facts = "; ".join(f"{k}: {v}" for k, v in piece.facts.items() if k != "fingerprint")
    text = piece.text.replace("\n", "\n    ")
    return f"{piece.label}{' (not read yet)' if unread else ''}{f' [{facts}]' if facts else ''}\n    {text}"


def run_pieces(args) -> int:
    wiki = Wiki(Path(args.project))
    doc, version = _document(args.document)
    pieces = wiki.pieces(doc, version)
    unread = wiki.unread(doc) if not version else set()
    chosen = [p for p in pieces if (not args.only or p.n in read_ranges(args.only)) and (not args.unread or p.n in unread)]
    used, done = 0, []
    for piece in chosen:
        text = _shown(piece, piece.n in unread and not args.unread)
        if done and used + len(text) > MOST_LETTERS:
            break
        print(text)
        used += len(text)
        done.append(piece.n)
    print(f"\n{len(done)} of {len(chosen)} pieces shown." if chosen else "No such pieces." if args.only else "Every piece was read.")
    if len(done) < len(chosen):
        # Not "from this one to the last": a piece that a newer version added has a high number and stands in the middle.
        left = ranges(p.n for p in chosen[len(done):]).replace(", ", ",")
        print(f"Go on with: project-wiki pieces {_quoted(args.project)} {doc}{f'-v{version}' if version else ''} --only {left}" + (" --unread" if args.unread else ""))
    if unread & set(done):
        print(f"When you have read them: project-wiki read {_quoted(args.project)} {doc} {ranges(unread & set(done)).replace(', ', ',')}")
    return 0


def _quoted(text: str) -> str:
    return text if re.fullmatch(r"[\w./~-]+", text) else "'" + text.replace("'", "'\\''") + "'"


def _document(name: str) -> tuple[str, int]:
    match = re.fullmatch(r"(?:.*/)?([a-z0-9][a-z0-9-]*?)(?:-v(\d+))?(?:\.md)?", name)
    if not match:
        raise Problem(f"{name!r} is not the name of a document.")
    return match[1], int(match[2] or 0)


def _pointer(text: str) -> tuple[str, int, int]:
    match = re.fullmatch(r"\[*([^#]+)#p(\d+)(?:\|.*)?\]*", text)
    if not match:
        raise Problem(f"{text!r} does not point at a piece. Write it as document#p12.")
    return *_document(match[1]), int(match[2])


def run_show(args) -> int:
    wiki = Wiki(Path(args.project))
    for text in args.pointers:
        doc, version, number = _pointer(text)
        piece = next((p for p in wiki.pieces(doc, version) if p.n == number), None)
        if piece is None:
            raise Problem(f"There is no piece {text}.")
        facts = wiki.versions()[doc][version - 1 if version else -1].facts
        print(f"{facts['title']}, version {facts['version']} of {facts['date']}, from {facts['origin']}\n{_shown(piece)}")
        print(f"Pages that point at it: {', '.join(f'[[{path.stem}]]' for path in wiki.pointing_at(doc, version, number)) or 'none'}\n")
    return 0


def run_read(args) -> int:
    wiki = Wiki(Path(args.project))
    doc, _ = _document(args.document)
    with wiki.alone():
        numbers = {p.n for p in wiki.pieces(doc)} if args.pieces == "all" else read_ranges(args.pieces)
        read_now, count = wiki.mark_read(doc, numbers)
    left = wiki.unread(doc)
    print(f"{doc}: {read_now} of {count} pieces read." + (f" Not read yet: {ranges(left)}" if left else ""))
    return 0


def run_picture_text(args) -> int:
    wiki = Wiki(Path(args.project))
    doc, version, number = _pointer(args.picture)
    if version:
        raise Problem("Words can be added to a picture of the current version only.")
    texts = [tidy(part)[0] for part in re.split(r"\n\s*\n", sys.stdin.read())]
    texts = [text for text in texts if text]
    if not texts:
        raise Problem("Give the words you read in the picture on standard input, with an empty line between two pieces.")
    with wiki.alone():
        added = wiki.add_picture_text(doc, number, texts)
    print(f"Saved the words of {doc}#p{number} as {ranges(p.n for p in added)}, each marked as read from the picture.")
    return 0


def run_checked(args) -> int:
    wiki = Wiki(Path(args.project))
    with wiki.alone():
        path = wiki.page(args.page)
        text = read(path)
        if not pages.properties(text).get("check_again"):
            raise Problem(f"{wiki.name(path)} is not marked check_again.")
        result = Result()
        check_page(wiki, path, _Sources(wiki), result, waiting_counts=False)
        if result.problems:
            print("Still marked, because the page does not fit the current version yet:")
            print("\n".join(f"- {problem}" for problem in result.problems))
            return 1
        write(path, pages.set_property(text, "check_again", None))
        wiki.log(f"Checked [[{path.stem}]] again: {args.what}")
    print(f"{wiki.name(path)} is no longer marked.")
    return 0


def run_log(args) -> int:
    wiki = Wiki(Path(args.project))
    with wiki.alone():
        wiki.log(args.text)
    print("Logged in timeline.md.")
    return 0


def run_check(args) -> int:
    wiki = Wiki(Path(args.project))
    result = check(wiki)
    if result.problems:
        print(f"Problems: {len(result.problems)}")
        print("\n".join(f"- {problem}" for problem in result.problems))
    if result.open:
        print(f"Open, not wrong: {len(result.open)}")
        print("\n".join(f"- {item}" for item in result.open))
    print(f"{'FAILED' if result.problems else 'Passed'}: {count_of(result.pages, 'page')}, {count_of(result.pointers, 'pointer')} to pieces, {count_of(result.quotes, 'quote')}.")
    return 1 if result.problems else 0


def _arguments() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="project-wiki", description="Keeps the documents of a project as numbered pieces, and checks the pages that rest on them.")
    top.add_argument("--version", action="version", version=VERSION)
    commands = top.add_subparsers(dest="command", required=True, metavar="command")

    def command(name: str, run, words: str, project: bool = True):
        one = commands.add_parser(name, help=words, description=words)
        one.set_defaults(run=run)
        if project:
            one.add_argument("project", help="the project's folder")
        return one

    one = command("list", run_list, "List the projects in the wiki folder, with what each is about and its next step.", project=False)
    one.add_argument("root", help="the folder that holds one folder for each project")
    one = command("new", run_new, "Start a project's wiki.", project=False)
    one.add_argument("root", help="the folder that holds one folder for each project; not in a git repository")
    one.add_argument("name", help="the project's folder name, such as pickup-lockers")
    one.add_argument("--title", required=True)
    one.add_argument("--about", required=True, help="one sentence that tells this project from others like it")
    one.add_argument("--applies-to", action="append", metavar="WHAT", help="what belongs to it, such as repo:locker-service or jira:LOCK-*; can be given again")
    one = command("add", run_add, "Save files unchanged, cut them into numbered pieces, and compare a newer version with the one before. "
                  "On a file that is saved already, --date, --title, --url and --their-version correct what its page says.")
    one.add_argument("files", nargs="+", metavar="file")
    one.add_argument("--origin", required=True, help="where the files come from, such as confluence, jama, jira, email or meeting")
    one.add_argument("--replaces", default="", metavar="DOCUMENT", help="this file is a newer version of that saved document, also when it goes back to an earlier text")
    one.add_argument("--new", action="store_true", help="this is another document, although it looks like a saved one")
    one.add_argument("--doc", default="", metavar="NAME", help="the short name to point at it with; made from the file's name otherwise")
    one.add_argument("--title", default="")
    one.add_argument("--url", default="", help="the address the file was exported from")
    one.add_argument("--date", default="", help="the document's date, as 2026-03-02, when the file does not say it")
    one.add_argument("--their-version", default="", help="the version the document gives itself, such as 0.4")
    one.add_argument("--id-column", default="", help="the column with the rows' own IDs, when it is not recognised")
    one.add_argument("--status-column", default="", help="the column with the rows' status, when it is not recognised")
    one = command("pieces", run_pieces, "Show a document's pieces.")
    one.add_argument("document", help="its short name, or name-v1 for an earlier version")
    one.add_argument("--only", default="", metavar="PIECES", help="such as p1-p40 or p3,p9")
    one.add_argument("--unread", action="store_true", help="only pieces nobody noted as read")
    one = command("show", run_show, "Show single pieces, the document and version they come from, and the pages that rest on them.")
    one.add_argument("pointers", nargs="+", metavar="document#p12")
    one = command("read", run_read, "Note which pieces were read.")
    one.add_argument("document")
    one.add_argument("pieces", help="such as p1-p40, or all")
    one = command("picture-text", run_picture_text, "Save the words you read in a picture, from standard input, marked as read from it.")
    one.add_argument("picture", metavar="document#p12")
    one = command("checked", run_checked, "Take the check_again mark off a page, when its pointers and quotes fit the current version.")
    one.add_argument("page", help="such as requirements/holding-time")
    one.add_argument("what", help="what you found, for the log")
    one = command("log", run_log, "Add a line to timeline.md.")
    one.add_argument("text")
    command("check", run_check, "Check that every page points at real pieces, every quote is in its source, and no saved file was changed.")
    return top


if __name__ == "__main__":
    sys.exit(main())
