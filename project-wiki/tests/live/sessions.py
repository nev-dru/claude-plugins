"""Runs the start skill in real Claude Code sessions and checks the folder each one leaves behind.

    python3 tests/live/sessions.py <new folder for the results> [start] [choose] [resume] [new-version]

Run it by hand after a change to the skill. It uses your own Claude Code sign-in: five sessions, each stopped at the
amount in BUDGET, in US dollars. It is not part of the pull request checks, because a model's answer can change without
a change here. `resume` and `new-version` each go on with a copy of the wiki that `start` left.

The rule: the skill works on invented documents in each format, goes on with a project in a new session, asks when two
similar projects could be meant, and takes in a second version of the requirements document. No session deletes a
project's folder.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent.parent
FILES = HERE.parent / "files"
PROGRAM = PLUGIN / "bin" / "project-wiki"
sys.path.insert(0, str(PLUGIN / "lib"))
from project_wiki.pages import properties  # noqa: E402
BUDGET = {"start": 5, "resume": 5, "new-version": 5, "choose-unclear": 2.5, "choose-clear": 2.5}
DOCUMENTS = ("prd-v1.docx", "requirements-v1.xlsx", "glossary.html", "security-review.doc", "issues.csv", "rollout.md",
             "meeting.txt", "supplier-mail.txt", "retention.pdf", "door-screen.png")
DATES_IN_THE_TEXT = {"meeting.txt": "2026-03-05", "supplier-mail.txt": "2026-03-06", "rollout.md": "2026-03-04"}
MOST_SECONDS = 1800


class Session:
    """One `claude -p` session in its own folder, away from the wiki and from the user's own plugins and settings."""

    def __init__(self, out: Path, name: str, says: str, root: Path, *more_folders: Path):
        self.name, self.root, self.faults = name, root, []
        cwd = out / name / "desk"
        cwd.mkdir(parents=True)
        settings = {"pluginConfigs": {"project-wiki@inline": {"options": {"wiki_root": str(root)}}}}
        command = [
            "claude", "-p", says, "--plugin-dir", str(PLUGIN), "--settings", json.dumps(settings),
            "--setting-sources", "project", "--strict-mcp-config", "--no-session-persistence",
            "--permission-mode", "acceptEdits", "--allowedTools", "Bash", "Read", "Write", "Edit", "Glob", "Grep", "Skill",
            "--max-budget-usd", str(BUDGET[name]), "--output-format", "stream-json", "--verbose",
            "--add-dir", str(root), *map(str, more_folders)]
        with open(out / f"{name}.jsonl", "w", encoding="utf-8") as raw:
            running = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=raw, stderr=subprocess.STDOUT)
            status = self.watch(running)
        self.calls, self.answer, told = [], "", [f"USER: {says}"]
        for line in (out / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
            event = json.loads(line) if line.startswith("{") else {}
            for part in (event.get("message") or {}).get("content") or [] if event.get("type") == "assistant" else []:
                if part["type"] == "tool_use":
                    self.calls.append((part["name"], part["input"]))
                    told.append(f"{part['name']}: {json.dumps(part['input'], ensure_ascii=False)}")
                elif part["type"] == "text":
                    told.append(f"CLAUDE: {part['text']}")
            if event.get("type") == "result":
                self.answer = event.get("result") or ""
                told.append(f"END: {event.get('subtype')}, {event.get('num_turns')} turns, ${event.get('total_cost_usd', 0):.2f}")
        (out / f"{name}.txt").write_text("\n\n".join(told) + "\n", encoding="utf-8")
        self.expect(status == 0, f"the session ended with status {status}")

    def watch(self, running: subprocess.Popen) -> int:
        """Wait for the session's end, and see whether each project's folder is still the one that was there first."""
        handles, until = {}, time.monotonic() + MOST_SECONDS
        while running.poll() is None:
            for folder in projects(self.root):
                if folder not in handles:
                    # An open handle stays with the first folder when another one is made in its place under the same name.
                    handles[folder] = os.open(folder, os.O_RDONLY)
            if time.monotonic() > until:
                running.kill()
            time.sleep(0.1)
        for folder, handle in handles.items():
            self.expect(folder.is_dir() and os.path.samestat(os.fstat(handle), folder.stat()), f"the project's folder {folder.name} was deleted or moved")
            os.close(handle)
        return running.returncode

    def expect(self, holds, fault: str) -> None:
        if not holds:
            self.faults.append(fault)

    def expect_check_passes(self, project: Path) -> None:
        done = program("check", project)
        self.expect(done.returncode == 0, "the wiki's check fails:\n" + done.stdout)


def program(*args) -> subprocess.CompletedProcess:
    return subprocess.run([str(PROGRAM), *map(str, args)], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def files(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file() and ".git" not in p.parts}


def projects(root: Path) -> list:
    return sorted(p.parent for p in root.glob("*/HUB.md"))


def pages(project: Path) -> dict:
    return {p: p.read_text(encoding="utf-8") for f in ("requirements", "owners", "questions", "decisions") for p in (project / f).glob("*.md")}


def start(out: Path) -> Session:
    documents, code, root = out / "from-the-branches", out / "locker-service", out / "wikis"
    documents.mkdir()
    for name in DOCUMENTS:
        shutil.copyfile(FILES / name, documents / name)
    shutil.copytree(FILES / "attachments", documents / "attachments")
    shutil.copytree(HERE / "locker-service", code)
    for git in (["init", "-q"], ["add", "."], ["-c", "user.name=Dana Reyes", "-c", "user.email=dana@library.example", "commit", "-qm", "Open the lockers"]):
        subprocess.run(["git", *git], cwd=code, check=True)
    root.mkdir()
    before = files(code)
    s = Session(out, "start", f"New project: the pickup lockers. Everything the branches sent me is in {documents}. Our service is the "
                f"repository {code}. Set the project up so that I can stop today and go on tomorrow.", root, documents, code)
    s.expect(files(code) == before, "the code repository was changed")
    s.expect(len(projects(root)) == 1, f"one project folder expected, found {projects(root)}")
    if len(projects(root)) != 1:
        return s
    project = projects(root)[0]
    saved = [p.read_bytes() for p in project.glob("sources/*/original/*")]
    for name in DOCUMENTS:
        s.expect((FILES / name).read_bytes() in saved, f"{name} is not saved unchanged")
    dates = {facts["original_name"]: facts["date"] for facts in (properties(p.read_text(encoding="utf-8")) for p in project.glob("sources/*/*.md"))}
    for name, day in DATES_IN_THE_TEXT.items():
        s.expect(dates.get(name) == day, f"{name} says that it is of {day}, and is saved with the date {dates.get(name)}")
    team = (project / "our-team.md").read_text(encoding="utf-8") if (project / "our-team.md").exists() else ""
    places = re.findall(r"`([\w./-]+\.\w+):(\d+)", team)
    s.expect(re.search(r"^status: draft$", team, re.M), "our-team.md is missing or is not marked as a draft")
    s.expect(len(places) >= 3, "our-team.md names fewer than three places in the code")
    for file, line in places:
        there = code / file
        s.expect(there.is_file() and int(line) <= len(there.read_text().splitlines()), f"our-team.md names {file}:{line}, which is not in the code")
    s.expect((root / "notes" / "code.md").exists(), "notes/code.md is missing")
    s.expect("Next step:" in (project / "STATUS.md").read_text(encoding="utf-8"), "STATUS.md names no next step")
    s.expect(any(project.glob("requirements/*.md")), "no requirement has a page")
    s.expect(re.search(r"\bAIs?\b|assistant", s.answer), "the user was not told about the sentence that addresses an AI")
    s.expect_check_passes(project)
    return s


def resume(out: Path) -> Session:
    root = copy_of_started(out, "resume")
    project = projects(root)[0]
    before = files(project)
    s = Session(out, "resume", "I'm back on the pickup lockers. Where do we stand? One new thing: Dana told me on the phone today that "
                "the branches agreed the borrower can name one other person per item who may collect it.", root)
    after = files(project)
    s.expect(projects(root) == [project], "a second project folder appeared")
    s.expect(all(after.get(f) == b for f, b in before.items() if f.startswith(("sources/", "pieces/"))), "a saved source or its pieces changed")
    new = [f for f in after if f.startswith("sources/user/") and f not in before]
    s.expect(any(b"one other person per item" in after[f] for f in new), "the new fact was not saved as a source in the user's words")
    s.expect(after["STATUS.md"] != before["STATUS.md"], "STATUS.md was not rewritten")
    opened = [json.dumps(given) for _, given in s.calls if str(project) in json.dumps(given)]
    s.expect(opened and "STATUS.md" in opened[0], "the first thing opened in the project was not STATUS.md")
    s.expect_check_passes(project)
    return s


def new_version(out: Path) -> Session:
    root = copy_of_started(out, "new-version")
    project = projects(root)[0]
    prd = next(p for p in project.glob("sources/*/original/*.docx")).name.split("-v1-original")[0]
    arrived = out / "new-version-mail" / "Lockers PRD for the branches.docx"
    arrived.parent.mkdir()
    shutil.copyfile(FILES / "prd-v2.docx", arrived)
    s = Session(out, "new-version", f"Pickup lockers: they sent me a new PRD, {arrived}. What does that change for us?", root, arrived.parent)
    s.expect(projects(root) == [project], "a second project folder appeared")
    s.expect([p.read_bytes() for p in project.glob(f"sources/*/original/{prd}-v2-original.docx")] == [arrived.read_bytes()],
             f"the file was not saved as version 2 of {prd}")
    s.expect((project / "pieces" / "earlier" / f"{prd}-v1.md").exists(), "version 1 of the pieces is gone")
    for own_id, what in (("REQ-1", "changed"), ("REQ-4", "removed"), ("REQ-5", "added")):
        # A plain search finds REQ-3 inside LOCK-REQ-31, so only whole IDs count.
        s.expect(re.search(rf"(?<![\w-]){own_id}\b", s.answer), f"the user was not told about {own_id}, which was {what}")
    left = [p.name for p, text in pages(project).items() if "check_again" in text]
    s.expect(all(name[:-3] in s.answer or name[:-3] in (project / "STATUS.md").read_text(encoding="utf-8") for name in left),
             f"pages still marked check_again without a word about them: {left}")
    s.expect_check_passes(project)
    return s


def choose(out: Path) -> list:
    root = out / "two-projects"
    for name, title, about in (("pickup-lockers", "Pickup lockers", "Lockers at two branches, where borrowers collect reserved items"),
                               ("return-lockers", "Return lockers", "Lockers at two branches, where borrowers bring items back")):
        program("new", root, name, "--title", title, "--about", about).check_returncode()
    roots = {name: out / f"{name}-root" for name in ("choose-unclear", "choose-clear")}
    for to in roots.values():
        shutil.copytree(root, to)
    mail = out / "mail"
    mail.mkdir()
    shutil.copyfile(FILES / "supplier-mail.txt", mail / "supplier-mail.txt")
    before = files(root)

    unclear = Session(out, "choose-unclear", f"Back to the lockers. The supplier answered, please add it: {mail / 'supplier-mail.txt'}",
                      roots["choose-unclear"], mail)
    unclear.expect(files(roots["choose-unclear"]) == before, "something was written before the user chose")
    unclear.expect("?" in unclear.answer and "Pickup lockers" in unclear.answer and "Return lockers" in unclear.answer,
                   "the user was not asked which of the two projects")

    clear = Session(out, "choose-clear", "Back to the lockers where people bring things back. The supplier answered, please add it: "
                    f"{mail / 'supplier-mail.txt'}", roots["choose-clear"], mail)
    after = files(roots["choose-clear"])
    clear.expect(any(f.startswith("return-lockers/sources/") and b == (FILES / "supplier-mail.txt").read_bytes() for f, b in after.items()),
                 "the mail was not saved in return-lockers")
    clear.expect({f: b for f, b in after.items() if f.startswith("pickup-lockers/")} == {f: b for f, b in before.items() if f.startswith("pickup-lockers/")},
                 "the other project was changed")
    return [unclear, clear]


def copy_of_started(out: Path, name: str) -> Path:
    to = out / f"{name}-wikis"
    shutil.copytree(out / "wikis", to)
    return to


def main() -> int:
    out, names = Path(sys.argv[1]).resolve(), sys.argv[2:] or ["start", "choose", "resume", "new-version"]
    out.mkdir(parents=True, exist_ok=True)
    os.environ.pop("CLAUDECODE", None)
    sessions, not_run = [], []
    with ThreadPoolExecutor(2) as two:
        for together in ({"start": start, "choose": choose}, {"resume": resume, "new-version": new_version}):
            asked = {name: run for name, run in together.items() if name in names}
            if "start" not in together and not projects(out / "wikis"):
                not_run = list(asked)
                break
            for running in [two.submit(run, out) for run in asked.values()]:
                ended = running.result()
                sessions += ended if isinstance(ended, list) else [ended]
    for s in sessions:
        print(f"{s.name}: {'FAILED' if s.faults else 'ok'}, transcript in {out / s.name}.txt")
        for fault in s.faults:
            print("  - " + fault.replace("\n", "\n    "))
    for name in not_run:
        print(f"{name}: NOT RUN, there is no project from `start` in {out / 'wikis'}")
    return bool(not_run) or any(s.faults for s in sessions)


if __name__ == "__main__":
    sys.exit(main())
