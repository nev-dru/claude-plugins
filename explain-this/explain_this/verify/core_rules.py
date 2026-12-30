import re
import sqlite3

from explain_this.models import Citation, ConceptMap, Lesson, Step
from explain_this.store.queries import node_by_key
from explain_this.verify import Report, VerifyContext, register

MIN_QUOTE_CHARS = 8


def quote_problem(body: str, quote: str, where: str) -> str | None:
    """Why a quote can't be trusted to point at one exact place in `body` (the text called `where`), or
    None. One rule for every text that may be quoted: a unit of the index, a commit message, a passage."""
    n = body.count(quote)
    if n == 0:
        return f"quote not found verbatim in {where}: {quote[:60]!r}"
    if n > 1:
        return f"quote appears {n} times in {where}; quote more of the line so it is unique: {quote[:60]!r}"
    if (
        len("".join(quote.split())) < MIN_QUOTE_CHARS and quote.strip() != body.strip()
    ):  # a whole unit is exact
        return f"quote is too short to locate reliably (under {MIN_QUOTE_CHARS} characters): {quote!r}"
    return None


def citation_problem(conn: sqlite3.Connection, c: Citation) -> str | None:
    """Why a citation can't be trusted to point at one exact place in its unit, or None."""
    row = node_by_key(conn, c.unit_id)
    if row is None:
        return f"unit {c.unit_id!r} does not exist"
    return quote_problem(row["body"] or "", c.quote, c.unit_id)


def mentions(text: str, terms: list[str]) -> list[str]:
    """The terms that appear in text as whole words, ignoring case."""
    return [t for t in terms if t.strip() and re.search(rf"(?<!\w){re.escape(t)}(?!\w)", text, re.IGNORECASE)]


@register("core")
def citations(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    for where, c in lesson.all_citations():
        if (problem := citation_problem(ctx.store, c)) is not None:
            report.error("citations", where, problem)
    for i, step in enumerate(lesson.steps):
        _step_has_citations(i, step, ctx, report)
    _concept_citations(ctx, report)


def _step_has_citations(i: int, step: Step, ctx: VerifyContext, report: Report) -> None:
    for j, claim in enumerate(step.claims):
        if claim.confidence != "background" and not claim.citations:
            report.error("citations", f"steps[{i}].claims[{j}]", "claim has no citation")
    if step.figure and node_by_key(ctx.store, step.figure.unit_id) is None:
        report.error("citations", f"steps[{i}].figure", f"unit {step.figure.unit_id!r} does not exist")


def _concept_citations(ctx: VerifyContext, report: Report) -> None:
    for concept in ctx.concepts.concepts if ctx.concepts else []:
        for c in concept.citations:
            if (problem := citation_problem(ctx.store, c)) is not None:
                report.error("citations", f"concepts[{concept.id}]", f"concept citation: {problem}")


def first_introductions(lesson: Lesson) -> dict[str, int]:
    """Step index where each concept is FIRST introduced (a later step may revisit it)."""
    out: dict[str, int] = {}
    for i, step in enumerate(lesson.steps):
        for concept in step.introduces:
            out.setdefault(concept, i)
    return out


@register("core")
def background(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    del ctx
    if lesson.meta.source_type == "topic":
        return
    for i, step in enumerate(lesson.steps):
        for j, claim in enumerate(step.claims):
            if claim.confidence == "background":
                report.error(
                    "background",
                    f"steps[{i}].claims[{j}]",
                    "background knowledge has no place in a lesson about code: cite the lines that show it",
                )


def _find_cycle(cm: ConceptMap) -> list[str] | None:
    graph = {c.id: [p.concept_id for p in c.prerequisites] for c in cm.concepts}
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for nxt in graph.get(node, []):
            if state.get(nxt) == 1:
                return [*stack[stack.index(nxt) :], nxt]
            if state.get(nxt) is None and (found := visit(nxt)):
                return found
        stack.pop()
        state[node] = 2
        return None

    for node in graph:
        if state.get(node) is None and (found := visit(node)):
            return found
    return None


@register("core")
def concept_cycles(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    del lesson
    if ctx.concepts and (cycle := _find_cycle(ctx.concepts)):
        report.error("concept_cycles", "concepts", "prerequisite cycle: " + " -> ".join(cycle))


@register("core")
def ordering(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    taught = set(lesson.known_concepts)
    for i, step in enumerate(lesson.steps):
        for concept in step.uses:
            if concept not in taught:
                report.error("ordering", f"steps[{i}]", f"uses {concept!r} before it is introduced")
        taught |= set(step.introduces)
    for i, q in enumerate(lesson.questions):
        for concept in q.concepts:
            if concept not in taught:
                report.error(
                    "ordering", f"questions[{i}]", f"tests {concept!r}, which the lesson never teaches"
                )
    if ctx.concepts:
        _prereqs_respected(lesson, ctx.concepts, report)


def _prereqs_respected(lesson: Lesson, cm: ConceptMap, report: Report) -> None:
    introduced_at = first_introductions(lesson)
    known = set(lesson.known_concepts)
    for concept_id, i in introduced_at.items():
        concept = cm.by_id().get(concept_id)
        for pre in concept.prerequisites if concept else []:
            if pre.concept_id in known:
                continue
            j = introduced_at.get(pre.concept_id)
            if j is None or j >= i:
                report.error(
                    "ordering",
                    f"steps[{i}]",
                    f"{concept_id!r} needs {pre.concept_id!r}, which is not taught earlier",
                )


def _step_text(lesson: Lesson, i: int) -> str:
    step = lesson.steps[i]
    return " ".join([*(s.text for s in step.segments), *step.key_terms])


def _introduced_terms(lesson: Lesson, concepts: ConceptMap) -> list[set[str]]:
    """Per step: the surface terms taught by then (known concepts, and concepts introduced up to it)."""
    by_id = concepts.by_id()
    seen = {t.lower() for c in lesson.known_concepts if c in by_id for t in by_id[c].surface_terms}
    out: list[set[str]] = []
    for step in lesson.steps:
        seen |= {t.lower() for c in step.introduces if c in by_id for t in by_id[c].surface_terms}
        out.append(set(seen))
    return out


def _is_big_picture(i: int, step: Step) -> bool:
    """The one step that may name what is coming: it opens the lesson and teaches nothing itself. The mark
    alone is not enough, or any step could be excused from the check by carrying it."""
    return i == 0 and step.kind == "overview" and not step.introduces


def _first_mention(lesson: Lesson, terms: list[str], before: int, taught: list[set[str]]) -> int | None:
    for i in range(before):
        if _is_big_picture(i, lesson.steps[i]):
            continue
        if mentions(_step_text(lesson, i), [t for t in terms if t.lower() not in taught[i]]):
            return i
    return None


@register("core")
def surface_terms(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    """A later concept's term may not appear early, unless a concept taught by then shares it."""
    if not ctx.concepts:
        return
    introduced_at = first_introductions(lesson)
    taught = _introduced_terms(lesson, ctx.concepts)
    for concept in ctx.concepts.concepts:
        if concept.id in lesson.known_concepts or concept.id not in introduced_at:
            continue
        first = introduced_at[concept.id]
        early = _first_mention(lesson, concept.surface_terms, first, taught)
        if early is not None:
            report.error(
                "surface_terms",
                f"steps[{early}]",
                f"term for {concept.id!r} appears before step {first + 1} introduces it",
            )


@register("core")
def question_ids(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    """Answers, ratings and verified checks are keyed by question id, across both lists."""
    del ctx
    seen: set[str] = set()
    for name, qs in (("pre_questions", lesson.pre_questions), ("questions", lesson.questions)):
        for i, q in enumerate(qs):
            if q.id in seen:
                report.error("question_ids", f"{name}[{i}]", f"question id {q.id!r} is used more than once")
            seen.add(q.id)


@register("core")
def answer_lines(lesson: Lesson, ctx: VerifyContext, report: Report) -> None:
    for name, qs in (("pre_questions", lesson.pre_questions), ("questions", lesson.questions)):
        for i, q in enumerate(qs):
            for r in q.answer_lines:
                covered = ctx.store.execute(
                    "SELECT 1 FROM nodes WHERE path = ? AND start_line <= ? AND end_line >= ? "
                    "AND (kind != 'hunk' OR json_extract(attrs, '$.side') = 'new') LIMIT 1",
                    (r.path, r.start, r.end),
                ).fetchone()
                if r.end < r.start or covered is None:
                    report.error(
                        "answer_lines",
                        f"{name}[{i}]",
                        f"{r.path}:{r.start}-{r.end} is not a range of indexed source lines",
                    )
