"""What the stages ask a model: one structured answer per call, parsed with retries, cached in store.db,
logged for the usage report, and recordable for offline replay. claude.py makes the live calls."""

import contextlib
import hashlib
import json
import re
import threading
from collections.abc import Callable, Generator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from explain_this.config import STAGES, PipelineConfig
from explain_this.store.db import open_store

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
_FENCE = re.compile(r"^\s*```(?:json)?\s*\n(.*?)\n?```\s*$", re.DOTALL)


class ModelError(RuntimeError):
    pass


class ReplayMissingError(RuntimeError):
    pass


class NotCachedError(LookupError):
    """A caller that only reads the cache was asked something it holds no answer to."""


@dataclass(frozen=True)
class Ask:
    stage: str
    tier: str
    system: str
    user: str
    schema: dict[str, Any]

    def cache_key(self) -> str:
        blob = json.dumps([self.stage, self.tier, self.system, self.user, self.schema], sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def replay_key(self) -> str:
        """Recordings survive prompt edits: keyed by stage and input only."""
        return hashlib.sha256(f"{self.stage}\0{self.user}".encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Answer:
    content: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cached: bool = False

    def to_json(self) -> str:
        return json.dumps({k: v for k, v in asdict(self).items() if k != "cached"})

    def to_recording(self) -> str:
        """For people reading a diff: a JSON answer is stored as an indented object, not an escaped string."""
        d: dict[str, Any] = {k: v for k, v in asdict(self).items() if k != "cached"}
        with contextlib.suppress(json.JSONDecodeError):
            # Objects and lists only: a bare JSON string would come back without its quotes.
            if isinstance(parsed := json.loads(self.content), dict | list):
                d["content"] = parsed
        return json.dumps(d, indent=2, ensure_ascii=False) + "\n"

    @staticmethod
    def from_json(text: str, cached: bool = False) -> "Answer":
        d: dict[str, Any] = json.loads(text)
        content = d["content"]
        return Answer(
            content if isinstance(content, str) else json.dumps(content, ensure_ascii=False),
            str(d["model"]),
            int(d["input_tokens"]),
            int(d["output_tokens"]),
            float(d["cost_usd"]),
            cached,
        )


class Asker(Protocol):
    def __call__(self, ask: Ask) -> Answer: ...


class ReplayAsker:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def __call__(self, ask: Ask) -> Answer:
        f = self.folder / f"{ask.stage}-{ask.replay_key()}.json"
        if not f.exists():
            raise ReplayMissingError(f"no recording {f.name} for stage {ask.stage}; run `make record`")
        return Answer.from_json(f.read_text(encoding="utf-8"))


class RecordingAsker:
    def __init__(self, inner: Asker, folder: Path) -> None:
        self.inner = inner
        self.folder = folder

    def __call__(self, ask: Ask) -> Answer:
        answer = self.inner(ask)
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{ask.stage}-{ask.replay_key()}.json").write_text(
            answer.to_recording(), encoding="utf-8"
        )
        return answer


@dataclass(frozen=True)
class Call:
    stage: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cached: bool


@dataclass(frozen=True)
class Totals:
    calls: int
    cached: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass
class CallLog:
    calls: list[Call] = field(default_factory=list[Call])
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, stage: str, a: Answer) -> None:
        with self._lock:
            self.calls.append(Call(stage, a.model, a.input_tokens, a.output_tokens, a.cost_usd, a.cached))

    def totals(self) -> Totals:
        live = [c for c in self.calls if not c.cached]
        return Totals(
            calls=len(self.calls),
            cached=len(self.calls) - len(live),
            input_tokens=sum(c.input_tokens for c in live),
            output_tokens=sum(c.output_tokens for c in live),
            cost_usd=round(sum(c.cost_usd for c in live), 4),
        )

    def models(self) -> dict[str, str]:
        return {c.stage: c.model for c in self.calls}

    def to_dict(self) -> dict[str, object]:
        return {"totals": asdict(self.totals()), "calls": [asdict(c) for c in self.calls]}


def prompt(stage: str) -> str:
    return (PROMPTS_DIR / f"{stage}.md").read_text(encoding="utf-8")


def prompt_hashes() -> dict[str, str]:
    return {
        s: hashlib.sha256((PROMPTS_DIR / f"{s}.md").read_bytes()).hexdigest()[:12]
        for s in STAGES
        if (PROMPTS_DIR / f"{s}.md").exists()
    }


def strip_fences(text: str) -> str:
    m = _FENCE.match(text)
    return m.group(1) if m else text


def repair_request(user: str, previous: str, problems: list[str], what: str) -> str:
    """The original request, the previous answer and what to fix: one shape for every stage's repair. The
    wording is part of the cache key: changing it asks again for every cached and recorded repair."""
    return (
        f"{user}\n\n## Your previous answer\n{previous}\n\n## Problems to fix\n"
        + "\n".join(f"- {p}" for p in problems)
        + f"\nReturn the whole {what} again, corrected."
    )


def _errors(exc: ValidationError) -> str:
    return "\n".join(
        f"- {'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}" for e in exc.errors()[:20]
    )


@dataclass
class Caller:
    """What every stage uses to ask the model: cache, typed parse with retries, usage log."""

    asker: Asker
    store_path: Path
    pipeline: PipelineConfig
    use_cache: bool = True
    cache_only: bool = False  # never ask: raise NotCachedError for a request with no stored answer
    retries: int = 2
    system_for: Callable[[str], str] = prompt
    log: CallLog = field(default_factory=CallLog)
    _local: threading.local = field(default_factory=threading.local, repr=False)

    @contextmanager
    def tracking(self) -> Generator[list[str]]:
        """Collects the cache keys this thread asks for, so a failed piece of work can be forgotten."""
        keys: list[str] = []
        outer: list[str] | None = getattr(self._local, "keys", None)
        self._local.keys = keys
        try:
            yield keys
        finally:
            self._local.keys = outer
            if outer is not None:
                outer.extend(keys)

    def peeking(self) -> "Caller":
        """The same cache with no model behind it and its own log: what a run would get without asking."""
        return replace(self, cache_only=True, log=CallLog(), _local=threading.local())

    def forget(self, keys: list[str]) -> None:
        """Drop answers that led to a failure, so rerunning asks again instead of failing the same way."""
        with closing(open_store(self.store_path)) as conn:
            conn.executemany("DELETE FROM llm_cache WHERE key = ?", [(k,) for k in keys])

    def ask[T: BaseModel](self, stage: str, user: str, out: type[T]) -> T:
        system, schema, tier = self.system_for(stage), out.model_json_schema(), self.pipeline.tier_for(stage)
        message = user
        keys: list[str] = []
        for attempt in range(self.retries + 1):
            ask = Ask(stage, tier, system, message, schema)
            keys.append(ask.cache_key())
            answer = self._answer(ask)
            try:
                return out.model_validate_json(strip_fences(answer.content))
            except ValidationError as exc:
                if attempt == self.retries:
                    self.forget(keys)
                    raise ModelError(
                        f"{stage}: invalid output after {self.retries} retries:\n{_errors(exc)}"
                    ) from exc
                # Numbered, so each retry is a distinct cache key even when the errors repeat.
                message = (
                    f"{user}\n\n## Your previous answer was invalid "
                    f"(attempt {attempt + 1} of {self.retries + 1})\n{_errors(exc)}\n"
                    "Return corrected JSON only."
                )
        raise AssertionError("unreachable")

    def _answer(self, ask: Ask) -> Answer:
        key = ask.cache_key()
        if (tracked := getattr(self._local, "keys", None)) is not None:
            tracked.append(key)
        with closing(open_store(self.store_path)) as conn:
            row = conn.execute("SELECT response FROM llm_cache WHERE key = ?", (key,)).fetchone()
        if self.use_cache and row is not None:
            answer = Answer.from_json(str(row[0]), cached=True)
        elif self.cache_only:
            raise NotCachedError(ask.stage)
        else:
            answer = self.asker(ask)
            with closing(open_store(self.store_path)) as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO llm_cache(key, response, created_at) VALUES (?, ?, ?)",
                    (key, answer.to_json(), datetime.now(UTC).isoformat()),
                )
        self.log.add(ask.stage, answer)
        return answer
