"""What a change map holds: the two answers the model gives (which files make an area, and the sentences
about one area) and the page data built from them. Counts, files, lines and tests are worked out in code;
the model's part is names and sentences, each kept only while its quote checks out."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from explain_this.adapters.roles import Role
from explain_this.models import Citation

WhyKind = Literal["commit", "comment", "document", "session", "guess"]
SourceKind = Literal["commit", "comment", "code", "document", "session"]
# How much of a file the model was shown: every changed line, the start of each changed definition, an
# outline made in code (documents), or one line of facts (lock files, test data, empty files).
Sent = Literal["full", "part", "outline", "summary"]
Status = Literal["added", "changed", "deleted"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# -- what the model returns ---------------------------------------------------------------------------
class AreaPlan(_Model):
    title: str = Field(min_length=1)
    files: list[str]  # a changed path, or a folder ending in "/" for every changed file under it


class AreasOut(_Model):
    title: str = Field(min_length=1)
    areas: list[AreaPlan] = Field(min_length=1)


class Cited(_Model):
    text: str = Field(min_length=1)
    citations: list[Citation] = []


class WhyOut(_Model):
    text: str = Field(min_length=1)
    source: WhyKind
    citation: Citation | None = None


class EditOut(_Model):
    label: str = Field(min_length=1)
    citation: Citation


class AreaOut(_Model):
    what: list[Cited] = Field(min_length=1)
    why: WhyOut
    after: list[Cited] = []
    edit: list[EditOut] = []


# -- what the page shows ------------------------------------------------------------------------------
class Place(_Model):
    """A file, and the line in it when one is known. Paths are relative to the repository."""

    path: str
    line: int | None = None


class Sentence(_Model):
    text: str
    places: list[Place] = []


class Source(_Model):
    kind: SourceKind
    label: str
    quote: str
    place: Place | None = None


class Why(_Model):
    """`source` is None for a guess: the model found no stated reason, or its quote did not check out."""

    text: str
    source: Source | None = None


class FileRow(_Model):
    path: str
    role: Role
    status: Status
    added: int
    removed: int
    sent: Sent = "full"


class EditPoint(_Model):
    label: str
    place: Place


class Area(_Model):
    id: str
    title: str
    files: list[FileRow]
    finished: bool
    note: str = ""  # why it is unfinished
    what: list[Sentence] = []
    why: Why | None = None
    after: list[Sentence] = []
    blast: list[Sentence] = []
    surface: list[Sentence] = []  # settings, commands and the like this area changes: facts for After merging
    edit: list[EditPoint] = []
    tests: list[Place] = []
    more_tests: int = 0
    key: str = ""  # its files and changed code (lessons.area_key); "" when no lesson could be made on it


class NotRead(_Model):
    path: str
    reason: str


class Totals(_Model):
    files: int
    added: int
    removed: int


class Usage(_Model):
    """The model calls of the run that drew the page."""

    calls: int
    cached: int  # of `calls`, answered from the cache at no cost
    cost_usd: float  # at list prices


class ChangeMap(_Model):
    title: str
    change: str
    rev_range: str | None = None  # what gives git the same change again; None for uncommitted changes
    head: str
    repo: str
    editor: str
    built_at: str
    totals: Totals
    areas: list[Area]
    not_read: list[NotRead]
    blind: list[Sentence] = []  # what the index cannot see, so the blast radius may miss it
    usage: Usage | None = None
