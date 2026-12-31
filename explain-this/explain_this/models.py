"""Lesson and concept schemas. Source of truth for schema/*.json."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SourceType = Literal["code", "docs", "topic", "manual"]
Confidence = Literal["verified_by_run", "checked_against_source", "inferred", "not_found", "background"]
QuestionType = Literal[
    "predict",
    "trace",
    "purpose",
    "what_breaks",
    "explain_one_sentence",
    "which_source",
    "must_or_should",
    "concept_check",
    "worked_problem",
    "how_do_i",
]
QuestionFormat = Literal["multiple_choice", "short_answer", "click_lines", "order_steps", "flashcard"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Citation(_Model):
    unit_id: str = Field(min_length=1)
    quote: str = Field(min_length=1)

    @field_validator("quote")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("quote must not be blank")
        return v


class LineRange(_Model):
    path: str
    start: int = Field(ge=1)
    end: int = Field(ge=1)


class Segment(_Model):
    text: str = Field(min_length=1)
    target: list[Citation] = Field(min_length=1)


class Claim(_Model):
    text: str = Field(min_length=1)
    citations: list[Citation]
    confidence: Confidence


class Practice(_Model):
    task: str
    expected: str
    self_check: str
    citations: list[Citation] = Field(min_length=1)


class Figure(_Model):
    unit_id: str
    caption: str


class OpenQuestion(_Model):
    text: str
    citations: list[Citation] = Field(min_length=1)


class Step(_Model):
    id: str
    kind: Literal["overview", "concept"] = "concept"
    title: str
    subgoal_label: str
    introduces: list[str]
    uses: list[str]
    segments: list[Segment] = Field(min_length=1)
    key_terms: list[str]
    claims: list[Claim]
    summary: str = Field(min_length=1)
    practice: Practice | None = None
    figure: Figure | None = None
    diagram: str | None = None


class Choice(_Model):
    id: str
    text: str
    why_wrong: str | None = None


class OrderItem(_Model):
    id: str
    text: str
    citation: Citation


# Formats whose answer a check can compare with the code's behaviour via EXPLAIN_ANSWER.
CHECKABLE_FORMATS = frozenset({"multiple_choice", "short_answer", "order_steps"})


class Check(_Model):
    language: str
    code: str = Field(min_length=1)


class Question(_Model):
    id: str
    type: QuestionType
    format: QuestionFormat
    prompt: str = Field(min_length=1)
    concepts: list[str]
    explanation: str = Field(min_length=1)
    citations: list[Citation] = Field(min_length=1)
    choices: list[Choice] = []
    answer_key: str | None = None
    accepted: list[str] = []
    answer_lines: list[LineRange] = []
    items: list[OrderItem] = []
    answer_order: list[str] = []
    checklist: list[str] = []
    check: Check | None = None
    confidence_prompt: bool = True

    @model_validator(mode="after")
    def _format_rules(self) -> Self:
        rules = {
            "multiple_choice": self._check_mc,
            "short_answer": self._check_short,
            "click_lines": self._check_click,
            "order_steps": self._check_order,
            "flashcard": self._check_flashcard,
        }
        rules[self.format]()
        if self.check is not None and self.format not in CHECKABLE_FORMATS:
            raise ValueError(f"check needs one of {sorted(CHECKABLE_FORMATS)} (it compares EXPLAIN_ANSWER)")
        return self

    def _check_mc(self) -> None:
        if len(self.choices) < 3:
            raise ValueError("multiple_choice needs at least 3 choices")
        ids = {c.id for c in self.choices}
        if self.answer_key not in ids:
            raise ValueError("answer_key must be a choice id")
        if any(c.id != self.answer_key and not c.why_wrong for c in self.choices):
            raise ValueError("every wrong choice needs why_wrong")

    def _check_short(self) -> None:
        if not self.answer_key:
            raise ValueError("short_answer needs answer_key")

    def _check_click(self) -> None:
        if not self.answer_lines:
            raise ValueError("click_lines needs answer_lines")

    def _check_order(self) -> None:
        if len(self.items) < 3 or sorted(self.answer_order) != sorted(i.id for i in self.items):
            raise ValueError("order_steps needs >= 3 items and answer_order listing every item id once")

    def _check_flashcard(self) -> None:
        if not self.answer_key:
            raise ValueError("flashcard needs answer_key (the model answer)")
        if not 2 <= len(self.checklist) <= 4:
            raise ValueError("flashcard needs 2-4 checklist items")


class SourceRef(_Model):
    path: str
    rev: str


class AreaRef(_Model):
    """The area of a change map a lesson is about."""

    map: str  # the map's folder, beside the lesson's
    id: str
    title: str


class EarlierRef(_Model):
    """An earlier lesson on the same change whose ideas this one uses without teaching them again."""

    slug: str
    title: str
    ideas: list[str] = Field(min_length=1)


class LessonMeta(_Model):
    title: str
    source_type: SourceType
    sources: list[SourceRef]
    created: str
    goal: str
    familiarity: Literal["new", "somewhat", "expert"] = "somewhat"
    minutes: int = Field(ge=1)
    variant: str = "default"
    change: str = ""  # e.g. 'commit 1a2b3c4: "Retry failed payments"'
    area: AreaRef | None = None  # None when the lesson is about the whole change
    builds_on: list[EarlierRef] = []


class Overview(_Model):
    summary: str
    step_titles: list[str]


class GlossaryEntry(_Model):
    """A term the learner can click. Where the definition comes from is always shown."""

    term: str = Field(min_length=1)
    aliases: list[str] = []
    definition: str = Field(min_length=1)
    source: Literal["concept", "code", "general"]  # a taught concept, cited code, or general knowledge
    concept_id: str | None = None
    citations: list[Citation] = []
    taught_in: str = ""  # title of the earlier lesson that taught this concept, when this one does not

    @model_validator(mode="after")
    def _source_rules(self) -> Self:
        if self.source == "concept" and not self.concept_id:
            raise ValueError("a concept entry needs concept_id")
        if self.source == "code" and not self.citations:
            raise ValueError("a code entry needs citations")
        if self.source == "general" and self.citations:
            raise ValueError("a general entry has no citations")
        return self


class Lesson(_Model):
    meta: LessonMeta
    overview: Overview
    known_concepts: list[str]
    pre_questions: list[Question]
    steps: list[Step] = Field(min_length=1)
    questions: list[Question]
    open_questions: list[OpenQuestion]
    summary: list[str] = Field(min_length=1, max_length=5)
    glossary: list[GlossaryEntry] = []

    def all_citations(self) -> list[tuple[str, Citation]]:
        out: list[tuple[str, Citation]] = []
        for i, step in enumerate(self.steps):
            out += step_citations(f"steps[{i}]", step)
        for name, qs in (("pre_questions", self.pre_questions), ("questions", self.questions)):
            for i, q in enumerate(qs):
                out += question_citations(f"{name}[{i}]", q)
        for i, oq in enumerate(self.open_questions):
            out += [(f"open_questions[{i}]", c) for c in oq.citations]
        for i, g in enumerate(self.glossary):
            out += [(f"glossary[{i}]", c) for c in g.citations]
        return out


def step_citations(where: str, step: Step) -> list[tuple[str, Citation]]:
    out = [(f"{where}.segments[{j}]", c) for j, s in enumerate(step.segments) for c in s.target]
    out += [(f"{where}.claims[{j}]", c) for j, cl in enumerate(step.claims) for c in cl.citations]
    if step.practice:
        out += [(f"{where}.practice", c) for c in step.practice.citations]
    return out


def question_citations(where: str, q: Question) -> list[tuple[str, Citation]]:
    out = [(where, c) for c in q.citations]
    return out + [(f"{where}.items[{it.id}]", it.citation) for it in q.items]


class PrereqEdge(_Model):
    concept_id: str
    origin: Literal["parsed", "inferred", "human"]
    confidence: float = Field(default=1.0, ge=0, le=1)


class Concept(_Model):
    id: str
    name: str
    kind: Literal["fact", "concept", "procedure"]
    definition: str
    surface_terms: list[str]
    citations: list[Citation]
    prerequisites: list[PrereqEdge]
    depth: Literal[1, 2, 3] = 2  # 1 = what it is for, 2 = how it works, 3 = a detail (taught in that order)


class ConceptMap(_Model):
    concepts: list[Concept]

    def by_id(self) -> dict[str, Concept]:
        return {c.id: c for c in self.concepts}
