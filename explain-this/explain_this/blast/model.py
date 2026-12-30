"""What a blast radius holds (the JSON `explain-this blast --json` prints). Every list that joins code to code
comes twice: `certain`, where the using file's own scope or imports say what a name is, and `possible`,
where only the name matches."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from explain_this.adapters.roles import Role

Edge = Literal["calls", "references", "inherits", "imports"]
Change = Literal["added", "removed", "changed"]
CallerState = Literal["updated", "partly updated", "not updated"]
TestReach = Literal["reached", "possibly reached", "not reached"]
# "changed inside": the definition's own lines are as they were; something nested in it changed.
ChangeKind = Literal["added", "changed", "changed inside"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SymbolRef(_Model):
    key: str
    path: str
    name: str  # `Class.method` for a method
    kind: str
    line: int


class Use(_Model):
    """One place outside the changed lines that uses a changed symbol."""

    path: str
    role: Role
    test: bool
    symbol: str | None  # the function or class the use sits in; None at the top of the file
    edge: Edge
    lines: list[int]
    file_changed: bool  # the file is part of the change, these lines are not
    confidence: float


class Reach(_Model):
    """One changed symbol and the code outside the change that uses it."""

    symbol: SymbolRef
    change: ChangeKind
    tests: TestReach | None  # None for test code and for a class changed only inside its methods
    certain: list[Use]
    possible: list[Use]


class FileUse(_Model):
    target: SymbolRef
    edge: Edge
    lines: list[int]


class OutsideFile(_Model):
    """An unchanged file and every changed symbol it uses."""

    path: str
    role: Role
    uses: list[FileUse]


class OutsideFiles(_Model):
    product: list[OutsideFile]
    tests: list[OutsideFile]


class Caller(_Model):
    path: str
    symbol: str | None
    test: bool
    state: CallerState
    changed_lines: list[int]
    unchanged_lines: list[int]


class Signature(_Model):
    symbol: SymbolRef
    before: str
    after: str
    certain: list[Caller]
    possible: list[Caller]


class Removed(_Model):
    """A definition the change deletes, and the places that still use its name."""

    path: str
    name: str
    kind: str
    line: int  # in the old file
    still_named: list[str]  # `path:line`; matched by name only


class Dependency(_Model):
    file: str
    group: str
    name: str
    change: Change
    before: str | None
    after: str | None


class Setting(_Model):
    file: str
    key: str | None  # None when the file's format is not parsed
    change: Change
    before: str | None
    after: str | None


class EnvVar(_Model):
    name: str
    change: Literal["added", "removed"]
    sites: list[str]  # `path:line`


class Migration(_Model):
    path: str
    change: Change


class Flag(_Model):
    file: str
    kind: Literal["command", "flag"]
    command: str | None  # the command a flag belongs to, when the file says
    name: str
    change: Literal["added", "removed"]


class Untested(_Model):
    """Changed product code by whether a test reaches it through the links."""

    reached: int
    possibly_reached: list[SymbolRef]
    not_reached: list[SymbolRef]


class Blind(_Model):
    """Something the index cannot see, so the lists above may miss it."""

    what: str
    why: str
    examples: list[str] = []


class BlastRadius(_Model):
    base: str | None
    head: str
    files_changed: int
    changed: list[Reach]
    removed: list[Removed]
    outside_certain: OutsideFiles
    outside_possible: OutsideFiles
    signatures: list[Signature]
    dependencies: list[Dependency]
    lock_files: list[str]
    settings: list[Setting]
    environment: list[EnvVar]
    migrations: list[Migration]
    flags: list[Flag]
    untested: Untested
    cannot_see: list[Blind]
