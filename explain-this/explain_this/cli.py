import argparse
import json
import sys
import webbrowser
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from explain_this import __version__, paths
from explain_this.adapters import grammars
from explain_this.adapters.code import CodeAdapter
from explain_this.adapters.git import repo_root, resolve_changes, span
from explain_this.arealesson import Answers, AreaError, AreaLesson, make_lesson, open_map, prepare_lesson
from explain_this.blast import analyze
from explain_this.blast.text import render
from explain_this.build_lesson import BuildRefusedError, build, slugify
from explain_this.changemap import MapResult, Prepared, estimate_map, map_slug, prepare, run_map
from explain_this.changemap.lessons import Shelf
from explain_this.changemap.model import Area
from explain_this.changemap.older import OlderMapError
from explain_this.claude import ClaudeAsker, ClaudeError
from explain_this.comments import Inbox
from explain_this.config import Config, ConfigError, load_config
from explain_this.cost import Shown
from explain_this.engine import RunStopped
from explain_this.learner.ingest import EventError, ingest
from explain_this.llm import (
    Asker,
    Caller,
    ModelError,
    RecordingAsker,
    ReplayAsker,
    ReplayMissingError,
)
from explain_this.models import ConceptMap, Lesson
from explain_this.paths import store_path
from explain_this.pipeline.intake import (
    FAMILIARITY,
    GOALS,
    Intake,
    Scope,
    change_line,
    resolve_intake,
    scope_line,
    scope_of,
)
from explain_this.pipeline.run import NothingToExplainError, RunFailedError, run_lesson, usage_line
from explain_this.serving import USUAL_PORT, serve
from explain_this.store.db import get_meta, open_learner, open_store
from explain_this.store.queries import fts_search, node_by_id, stats
from explain_this.turn import ask_user, in_turn
from explain_this.verify import VerifyContext, verify

Handler = Callable[[argparse.Namespace], int]


def _cmd_schema(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, model in (("lesson", Lesson), ("concepts", ConceptMap)):
        text = json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n"
        (out / f"{name}.schema.json").write_text(text)
    return 0


def _project_root(path: Path) -> Path:
    """The git root (so subdirectories map to the same project store), or the path itself outside git."""
    try:
        return repo_root(path)
    except RuntimeError:
        return path


def _cmd_inspect(args: argparse.Namespace) -> int:
    conn = open_store(store_path(_project_root(Path(args.repo))))
    for name, count in stats(conn).items():
        print(f"{name}: {count}")
    print(f"indexed_commit: {get_meta(conn, 'indexed_commit') or '-'}")
    kinds = conn.execute("SELECT kind, count(*) FROM nodes GROUP BY kind ORDER BY 2 DESC").fetchall()
    print("node kinds: " + ", ".join(f"{k}={n}" for k, n in kinds))
    if args.query:
        print(f"query: {args.query}")
        for node_id in fts_search(conn, args.query, limit=5):
            row = node_by_id(conn, node_id)
            if row is not None:
                print(f"  {row['key']}  ({row['kind']})")
    return 0


def _cmd_setup(args: argparse.Namespace) -> int:
    wanted = [g.strip() for g in args.grammars.split(",") if g.strip()]
    try:
        fetched = grammars.download(wanted)
    except grammars.DownloadError as exc:
        print(f"setup failed: {exc}", file=sys.stderr)
        return 2
    done = ", ".join(fetched) + " downloaded" if fetched else "all already present"
    print(f"grammars cached in {paths.grammar_cache()}: {done}")
    return 0


def _cmd_adapt(args: argparse.Namespace) -> int:
    repo = repo_root(Path(args.repo))
    with in_turn(repo, args.command):
        report = CodeAdapter(repo, args.range).load(str(repo), open_store(store_path(repo)))
    print(report.summary())
    return 0


def _cmd_blast(args: argparse.Namespace) -> int:
    try:
        repo = repo_root(Path(args.repo))
        with in_turn(repo, args.command):  # over before printing, which a pager can hold up for hours
            conn = open_store(store_path(repo))
            report = CodeAdapter(repo, args.range).load(str(repo), conn)
            result = analyze(conn, resolve_changes(repo, args.range), report.skipped)
    except RuntimeError as exc:  # not a repository, no commits, or a range git cannot read
        print(f"blast failed: {exc}", file=sys.stderr)
        return 2
    for hint in sorted(report.hints):
        print(f"hint: {hint}", file=sys.stderr)
    print(result.model_dump_json(indent=2) if args.json else render(result, full=args.full).rstrip("\n"))
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"config: {exc}", file=sys.stderr)
        return 2
    lesson_path = Path(args.lesson)
    repo = repo_root(Path(args.repo))
    concepts_path = Path(args.concepts) if args.concepts else lesson_path.with_name("concepts.json")
    concepts = ConceptMap.model_validate_json(concepts_path.read_text()) if concepts_path.exists() else None
    ctx = VerifyContext(
        store=open_store(store_path(repo)),
        concepts=concepts,
        repo=repo,
        run_checks=not args.no_run,
        runner_overrides=cfg.runners,
    )
    with in_turn(repo, args.command):
        report = verify(json.loads(lesson_path.read_text()), ctx)
    for f in report.findings:
        print(f"{f.severity.upper():7} {f.rule:14} {f.where}: {f.message}")
    print(("PASS" if report.passed else "FAIL") + (" (stale)" if report.stale else ""))
    if args.json:
        Path(args.json).write_text(json.dumps(report.to_dict(), indent=2))
    return 0 if report.passed else 1


def _cmd_import(args: argparse.Namespace) -> int:
    data = json.loads(Path(args.file).read_text())
    try:
        stored = ingest(open_learner(), str(data["project_id"]), list(data["events"]))
    except (EventError, KeyError, TypeError) as exc:
        print(f"import failed: {exc}", file=sys.stderr)
        return 2
    project = str(data["project_id"])
    if project == slugify(project):  # the file names it: a folder of ours, never a path
        shelf = Shelf(paths.data_home() / "projects" / project / "lessons", project)
        shelf.refresh(str(e["lesson_slug"]) for e in data["events"])
    print(f"stored {stored} event(s)")
    return 0


def _print_findings(exc: BuildRefusedError) -> None:
    for f in exc.report.findings:
        print(f"{f.severity.upper():7} {f.rule:14} {f.where}: {f.message}")


def _cmd_build(args: argparse.Namespace) -> int:
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"config: {exc}", file=sys.stderr)
        return 2
    lesson_path = Path(args.lesson)
    repo = repo_root(Path(args.repo))
    concepts_path = Path(args.concepts) if args.concepts else lesson_path.with_name("concepts.json")
    concepts = ConceptMap.model_validate_json(concepts_path.read_text()) if concepts_path.exists() else None
    slug = args.slug or slugify(lesson_path.parent.name if lesson_path.stem == "lesson" else lesson_path.stem)
    try:
        with in_turn(repo, args.command):
            out = build(
                open_store(store_path(repo)),
                repo,
                json.loads(lesson_path.read_text()),
                concepts,
                slug,
                run_checks=not args.no_run,
                runner_overrides=cfg.runners,
            )
    except BuildRefusedError as exc:
        _print_findings(exc)
        print("FAIL: not built", file=sys.stderr)
        return 1
    print(f"built {out / 'index.html'}")
    return 0


def _tty_prompter(question: str, options: tuple[str, ...], default: str) -> str:
    while True:
        answer = ask_user(f"{question} [{'/'.join(options)}] ({default}): ").strip() or default
        if answer in options:
            return answer
        print(f"choose one of: {', '.join(options)}")


_NOTHING = "nothing to explain: no readable changed lines in this change"


def _confirm(args: argparse.Namespace) -> int | None:
    """None to go ahead; otherwise the exit code. Asked before any model call, after
    the scope line and the calls and cost the change map could take."""
    if args.price:
        return 0
    if args.yes:
        return None
    if not sys.stdin.isatty():
        print("no terminal to confirm on: re-run with --yes", file=sys.stderr)
        return 2
    return None if ask_user("Continue? [Y/n] ").strip().lower() in ("", "y", "yes") else 1


def _asker(args: argparse.Namespace) -> Asker:
    if args.replay_from:
        return ReplayAsker(Path(args.replay_from))
    live = ClaudeAsker()
    return RecordingAsker(live, Path(args.record_to)) if args.record_to else live


_RERUN = "Run the same command again to continue: finished model calls are cached."


def _guarded(work: Callable[[], int]) -> int:
    """Run `work`, turning what can go wrong in a model run into one line and an exit code."""
    try:
        return work()
    except NothingToExplainError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (ClaudeError, RunFailedError) as exc:  # failed answers are forgotten, finished ones stay cached
        print(f"FAIL: {exc}\n{_RERUN}", file=sys.stderr)
        return 1
    except (ModelError, ReplayMissingError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, RunStopped):
        print(f"stopped. {_RERUN}", file=sys.stderr)
        return 130
    except BuildRefusedError as exc:  # the final build re-verifies, e.g. a file edited during the run
        _print_findings(exc)
        print("FAIL: not built. A rerun reads the files as they are now.", file=sys.stderr)
        return 1
    except Exception as exc:  # one line, not a traceback
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
        print(f"FAIL: {type(exc).__name__}: {first}\n{_RERUN}", file=sys.stderr)
        return 1


@dataclass(frozen=True)
class _MapRun:
    """A change map ready to draw: everything that needs no model call is done and shown."""

    repo: Path
    cfg: Config
    scope: Scope
    caller: Caller
    prepared: Prepared
    shown: Shown


def _session_reasons(args: argparse.Namespace) -> str:
    if not args.reasons:
        return ""
    return sys.stdin.read() if args.reasons == "-" else Path(args.reasons).read_text(encoding="utf-8")


def _prepare_map(args: argparse.Namespace, session: str, lesson: bool) -> _MapRun | int:
    """The scope line, then the calls and highest cost of the map, then, when a `lesson` follows, what the
    two may cost together, then the question. An int is the exit code of a run that ends here."""
    repo = repo_root(Path(args.repo))
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"config: {exc}", file=sys.stderr)
        return 2
    scope = scope_of(repo, args.range)
    print(scope_line(scope), flush=True)  # before any stderr line, even when piped
    if scope.hunks == 0:
        print(_NOTHING, file=sys.stderr)
        return 2
    caller = Caller(_asker(args), store_path(repo), cfg.pipeline, use_cache=not args.fresh)
    with closing(open_store(store_path(repo))) as conn:
        prepared = prepare(conn, repo, args.range, cfg.map, change_line(scope), session)
        if not prepared.changed.rows:
            print(_NOTHING, file=sys.stderr)
            return 2
        price = estimate_map(conn, prepared, caller)
        print(price.line(), flush=True)
    if lesson:
        limit = f"${cfg.pipeline.max_cost_usd:.2f}"
        print(f"Then the lesson. The map and the lesson together stop at {limit}, your limit.", flush=True)
    if (code := _confirm(args)) is not None:
        return code
    return _MapRun(repo, cfg, scope, caller, prepared, price.most())


def _wants_open(args: argparse.Namespace) -> bool:
    return sys.stdout.isatty() if args.open is None else bool(args.open)


def _area_lines(areas: list[Area]) -> str:
    """Each area by the id `run --area` takes."""
    named = "\n".join(f"  {a.id:<4}{a.title}" for a in areas)
    return f"Areas, most important first. A lesson on one: explain-this run --area ID\n{named}"


def _draw_map(args: argparse.Namespace, run: _MapRun) -> MapResult:
    result = run_map(run.prepared, run.caller, run.cfg, slug=args.map_slug, shown=run.shown)
    page = result.folder / "index.html"
    print(f"built {page}", flush=True)
    print(_area_lines(result.areas), flush=True)
    print(usage_line(run.caller.log), flush=True)
    if _wants_open(args):
        webbrowser.open(page.as_uri())
    if result.unfinished:
        names = "; ".join(result.unfinished)
        print(f"{len(result.unfinished)} area(s) unfinished: {names}\n{_RERUN}", file=sys.stderr)
    return result


def _cmd_map(args: argparse.Namespace) -> int:
    session = _session_reasons(args)  # first: a command piped into this one may need its own turn to end
    with in_turn(repo_root(Path(args.repo)), args.command):
        run = _prepare_map(args, session, lesson=False)
        if isinstance(run, int):
            return run
        return _guarded(lambda: 1 if _draw_map(args, run).unfinished else 0)


def _lesson_after_map(args: argparse.Namespace, run: _MapRun, intake: Intake) -> int:
    """The map first, then the lesson, both under the one cost limit."""
    drawn = _draw_map(args, run)
    if drawn.unfinished:
        return 1
    left = run.cfg.pipeline.max_cost_usd - drawn.spent_usd
    if left <= 0:
        print(f"FAIL: the change map used the whole cost limit.\n{_RERUN}", file=sys.stderr)
        return 1
    pipeline = run.cfg.pipeline.model_copy(update={"max_cost_usd": left})
    folder = run_lesson(intake, run.scope, run.caller, run.cfg.model_copy(update={"pipeline": pipeline}))
    print(f"built {folder / 'index.html'}")
    return 0


def _map_of(args: argparse.Namespace, repo: Path) -> str:
    """The folder of the change map the area is on: the named one, or the one of the change asked about."""
    if args.map_slug is None:
        return map_slug(resolve_changes(repo, args.range))
    slug = slugify(args.map_slug)
    drawn_of = open_map(repo, slug).rev_range
    if args.range is not None and span(resolve_changes(repo, args.range)) != drawn_of:
        raise AreaError(f"The change map {slug} is of another change than {args.range}.")
    return slug


def _show_area(ready: AreaLesson) -> None:
    n = len(ready.area.files)
    print(f"Area {ready.area.id}: {ready.area.title} ({n} changed file{'' if n == 1 else 's'}).")
    if ready.focus.earlier:
        titles = [e.title for e in ready.focus.earlier]
        print(f"It may build on your lesson{'' if len(titles) == 1 else 's'} on {'; '.join(titles)}.")
    print(ready.price.line(), flush=True)


def _make_area(args: argparse.Namespace, ready: AreaLesson, caller: Caller, cfg: Config) -> int:
    page = make_lesson(ready, caller, cfg) / "index.html"
    print(f"built {page}")
    if _wants_open(args):
        webbrowser.open(page.as_uri())
    return 0


def _run_area(args: argparse.Namespace) -> int:
    """A lesson on one area of a change map already drawn: its price first, then the question."""
    repo = repo_root(Path(args.repo))
    try:
        cfg = load_config()
        caller = Caller(_asker(args), store_path(repo), cfg.pipeline, use_cache=not args.fresh)
        prompter = _tty_prompter if sys.stdin.isatty() else None
        answers = Answers(args.goal, args.familiarity, args.minutes, prompter)
        ready = prepare_lesson(repo, cfg, caller, _map_of(args, repo), args.area, answers)
    except (AreaError, ConfigError, OlderMapError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    _show_area(ready)
    if (code := _confirm(args)) is not None:
        return code
    return _guarded(lambda: _make_area(args, ready, caller, cfg))


def _run_change(args: argparse.Namespace, session: str) -> int:
    run = _prepare_map(args, session, lesson=True)
    if isinstance(run, int):
        return run
    intake = resolve_intake(
        run.repo,
        args.range,
        run.scope,
        goal=args.goal,
        familiarity=args.familiarity,
        minutes=args.minutes,
        slug=args.slug,
        prompter=_tty_prompter if sys.stdin.isatty() else None,
    )
    return _guarded(lambda: _lesson_after_map(args, run, intake))


def _cmd_run(args: argparse.Namespace) -> int:
    if args.area is not None and (args.reasons or args.slug):
        print("--area takes a map already drawn: leave out --reasons and --slug", file=sys.stderr)
        return 2
    session = _session_reasons(args)  # before the turn, as for `map`
    with in_turn(repo_root(Path(args.repo)), args.command):
        return _run_change(args, session) if args.area is None else _run_area(args)


def _cmd_serve(args: argparse.Namespace) -> int:
    return serve(_project_root(Path(args.repo)), args.port, args.map_slug, bool(args.open))


def _cmd_comments(args: argparse.Namespace) -> int:
    try:
        print("\n\n".join(Inbox(_project_root(Path(args.repo))).wait()))
    except KeyboardInterrupt:
        return 130
    return 0


def _model_run_arguments(p: argparse.ArgumentParser) -> None:
    """What `map` and `run` share: both draw the change map first."""
    p.add_argument(
        "range", nargs="?", default=None, help="A..B (default: uncommitted changes, else last commit)"
    )
    p.add_argument("--repo", default=".")
    p.add_argument(
        "--price", action="store_true", help="only say what it covers and may cost, without a model call"
    )
    p.add_argument("--yes", action="store_true", help="skip the confirmation")
    p.add_argument("--fresh", action="store_true", help="ignore cached model answers")
    p.add_argument(
        "--reasons",
        default=None,
        metavar="FILE",
        help="what the session that wrote the change says about why (- for stdin); shown as its own words",
    )
    p.add_argument("--map-slug", default=None, help="folder name of the change map")
    p.add_argument(
        "--open",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="open the page made in the browser (default: when run in a terminal)",
    )
    p.add_argument("--record-to", default=None, help=argparse.SUPPRESS)
    p.add_argument("--replay-from", default=None, help=argparse.SUPPRESS)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="explain-this")
    parser.add_argument("--version", action="version", version=f"explain-this {__version__}")
    sub = parser.add_subparsers(dest="command")
    p = sub.add_parser("schema", help="export JSON Schema files")
    p.add_argument("--out", default="schema")
    p.set_defaults(handler=_cmd_schema)
    p = sub.add_parser("inspect", help="print store stats and run a sample query")
    p.add_argument("--repo", default=".")
    p.add_argument("--query", default="")
    p.set_defaults(handler=_cmd_inspect)
    p = sub.add_parser("setup", help="one-time downloads (the only network step besides the model)")
    p.add_argument("--grammars", required=True, help="comma-separated tree-sitter language names")
    p.set_defaults(handler=_cmd_setup)
    p = sub.add_parser("adapt", help="load a git change into the project store")
    p.add_argument(
        "range", nargs="?", default=None, help="A..B (default: uncommitted changes, else last commit)"
    )
    p.add_argument("--repo", default=".")
    p.set_defaults(handler=_cmd_adapt)
    p = sub.add_parser("blast", help="print what a change reaches outside itself (no model, no network)")
    p.add_argument(
        "range", nargs="?", default=None, help="A..B (default: uncommitted changes, else last commit)"
    )
    p.add_argument("--repo", default=".")
    p.add_argument("--json", action="store_true", help="print everything as JSON instead of text")
    p.add_argument("--full", action="store_true", help="in text, list every row instead of the first few")
    p.set_defaults(handler=_cmd_blast)
    p = sub.add_parser("verify", help="check a lesson against the project store")
    p.add_argument("lesson")
    p.add_argument("--repo", default=".")
    p.add_argument("--concepts", default=None, help="concepts.json (default: next to the lesson)")
    p.add_argument("--no-run", action="store_true", help="skip running answer-key checks")
    p.add_argument("--json", default=None, help="also write the report as JSON")
    p.set_defaults(handler=_cmd_verify)
    p = sub.add_parser("import", help="import a feedback.json exported from a lesson opened from disk")
    p.add_argument("file")
    p.set_defaults(handler=_cmd_import)
    p = sub.add_parser("build", help="verify and build a lesson folder for the player")
    p.add_argument("lesson")
    p.add_argument("--repo", default=".")
    p.add_argument("--concepts", default=None)
    p.add_argument("--slug", default=None)
    p.add_argument("--no-run", action="store_true", help="skip running answer-key checks")
    p.set_defaults(handler=_cmd_build)

    p = sub.add_parser("map", help="draw the change map for a change: its areas, reasons and blast radius")
    _model_run_arguments(p)
    p.set_defaults(handler=_cmd_map)
    p = sub.add_parser(
        "run", help="draw the change map, then write a lesson for the change, verify it and build it"
    )
    _model_run_arguments(p)
    p.add_argument("--goal", choices=GOALS)
    p.add_argument("--familiarity", choices=FAMILIARITY)
    p.add_argument("--minutes", type=int, choices=(3, 6))
    p.add_argument("--slug", default=None, help="folder name of the lesson")
    p.add_argument(
        "--area",
        default=None,
        metavar="ID",
        help="make a lesson on this area of the change map already drawn, and nothing else",
    )
    p.set_defaults(handler=_cmd_run)
    p = sub.add_parser("serve", help="serve lessons on 127.0.0.1 and record learning events")
    p.add_argument("--repo", default=".")
    p.add_argument(
        "--port", type=int, default=None, help=f"(default: {USUAL_PORT}, or any free one while that is taken)"
    )
    p.add_argument("--map-slug", default=None, help="the change map to open, by its folder name")
    p.add_argument("--open", action="store_true", help="open the map, or the lesson list, in the browser")
    p.set_defaults(handler=_cmd_serve)
    p = sub.add_parser(
        "comments", help="wait for comments sent from Plannotator on a served change map, and print them"
    )
    p.add_argument("--repo", default=".")
    p.set_defaults(handler=_cmd_comments)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler: Handler | None = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return handler(args)
