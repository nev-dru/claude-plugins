"""Deterministic lesson verifier. Never calls a model."""

import importlib
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from explain_this.models import ConceptMap, Lesson


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: Literal["error", "warning"]
    where: str
    message: str


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list[Finding])
    verified_questions: set[str] = field(default_factory=set[str])
    stale: bool = False

    @property
    def passed(self) -> bool:
        return not any(f.severity == "error" for f in self.findings)

    def error(self, rule: str, where: str, message: str) -> None:
        self.findings.append(Finding(rule, "error", where, message))

    def warn(self, rule: str, where: str, message: str) -> None:
        self.findings.append(Finding(rule, "warning", where, message))

    def to_dict(self) -> dict[str, object]:
        return {
            "passed": self.passed,
            "stale": self.stale,
            "verified_questions": sorted(self.verified_questions),
            "findings": [f.__dict__ for f in self.findings],
        }


@dataclass
class VerifyContext:
    store: sqlite3.Connection
    concepts: ConceptMap | None = None
    repo: Path | None = None
    run_checks: bool = True
    runner_overrides: dict[str, str] = field(default_factory=dict[str, str])


Rule = Callable[[Lesson, VerifyContext, Report], None]
_RULES: dict[str, list[Rule]] = {}


def register(mode: str) -> Callable[[Rule], Rule]:
    def deco(fn: Rule) -> Rule:
        _RULES.setdefault(mode, []).append(fn)
        return fn

    return deco


def verify(data: dict[str, object] | Lesson, ctx: VerifyContext) -> Report:
    for module in ("core_rules", "code_rules"):  # importing a rules module registers its rules
        importlib.import_module(f"explain_this.verify.{module}")

    report = Report()
    if isinstance(data, Lesson):
        lesson = data
    else:
        try:
            lesson = Lesson.model_validate(data)
        except ValidationError as exc:
            for err in exc.errors():
                report.error("schema", ".".join(str(p) for p in err["loc"]), err["msg"])
            return report
    for rule in _RULES.get("core", []) + _RULES.get(lesson.meta.source_type, []):
        rule(lesson, ctx, report)
    return report
