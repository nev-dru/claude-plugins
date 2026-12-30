import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from explain_this.claude import ClaudeAsker
from explain_this.config import PipelineConfig
from explain_this.llm import (
    Answer,
    Ask,
    Caller,
    ModelError,
    RecordingAsker,
    ReplayAsker,
    ReplayMissingError,
)
from tests.model_fakes import CALL_USD, ScriptedAsker, answered_by


class Pair(BaseModel):
    a: int
    b: str


def caller(tmp_path: Path, asker: object, **kw: object) -> Caller:
    return Caller(
        asker,  # type: ignore[arg-type]
        tmp_path / "store.db",
        PipelineConfig(),
        system_for=lambda stage: f"system for {stage}",
        **kw,  # type: ignore[arg-type]
    )


def test_an_answer_is_parsed_and_logged_with_its_cost(tmp_path: Path) -> None:
    with answered_by(lambda _: '{"a": 1, "b": "x"}') as asks:
        c = caller(tmp_path, ClaudeAsker())
        assert c.ask("concept_map", "hello", Pair) == Pair(a=1, b="x")
    assert asks == [Ask("concept_map", "medium", "system for concept_map", "hello", Pair.model_json_schema())]
    (call,) = c.log.calls
    assert (call.stage, call.model, call.cost_usd, call.cached) == (
        "concept_map",
        "claude-fake",
        CALL_USD,
        False,
    )


def test_fenced_json_is_accepted(tmp_path: Path) -> None:
    asker = ScriptedAsker({"review": ['```json\n{"a": 2, "b": "y"}\n```']})
    assert caller(tmp_path, asker).ask("review", "u", Pair) == Pair(a=2, b="y")


def test_invalid_output_is_retried_with_the_errors(tmp_path: Path) -> None:
    asker = ScriptedAsker({"review": ['{"a": "not a number", "b": "x"}', '{"a": 3, "b": "x"}']})
    assert caller(tmp_path, asker).ask("review", "u", Pair) == Pair(a=3, b="x")
    retry = asker.asks[1].user
    assert retry.startswith("u\n") and "previous answer was invalid" in retry and "a:" in retry


def test_gives_up_after_two_retries(tmp_path: Path) -> None:
    asker = ScriptedAsker({"review": ["nope", "still nope", "never"]})
    with pytest.raises(ModelError, match="review"):
        caller(tmp_path, asker).ask("review", "u", Pair)
    assert asker.count("review") == 3


def test_identical_call_is_served_from_the_cache(tmp_path: Path) -> None:
    first = ScriptedAsker({"review": ['{"a": 1, "b": "x"}']})
    caller(tmp_path, first).ask("review", "u", Pair)
    again = caller(tmp_path, ScriptedAsker({}))  # would raise if it reached the model
    assert again.ask("review", "u", Pair) == Pair(a=1, b="x")
    assert again.log.calls[0].cached and again.log.totals().cached == 1


def test_fresh_ignores_the_cache(tmp_path: Path) -> None:
    caller(tmp_path, ScriptedAsker({"review": ['{"a": 1, "b": "x"}']})).ask("review", "u", Pair)
    fresh = ScriptedAsker({"review": ['{"a": 9, "b": "x"}']})
    assert caller(tmp_path, fresh, use_cache=False).ask("review", "u", Pair).a == 9


def test_record_then_replay(tmp_path: Path) -> None:
    folder = tmp_path / "rec"
    ask = Ask("questions", "medium", "sys", "user text", {})
    RecordingAsker(ScriptedAsker({"questions": ["{}"]}), folder)(ask)
    replayed = ReplayAsker(folder)(Ask("questions", "large", "a different prompt", "user text", {"x": 1}))
    assert replayed == Answer("{}", "scripted", 2, 0, 0.0)


def test_recordings_are_readable_json(tmp_path: Path) -> None:
    """One indented object per answer, not a JSON string inside JSON on one line: they are read in review."""
    folder = tmp_path / "rec"
    ask = Ask("review", "medium", "sys", "user text", {})
    answer = '{"items": [{"item": "sentence 1", "verdict": "supported", "note": "naïve"}]}'
    RecordingAsker(ScriptedAsker({"review": [answer]}), folder)(ask)
    [f] = folder.glob("*.json")
    text = f.read_text(encoding="utf-8")
    assert len(text.splitlines()) > 5 and '"verdict": "supported"' in text and "naïve" in text
    assert json.loads(ReplayAsker(folder)(ask).content) == json.loads(answer)
    plain = Ask("review", "medium", "sys", "other", {})
    RecordingAsker(ScriptedAsker({"review": ["not json"]}), folder)(plain)
    assert ReplayAsker(folder)(plain).content == "not json"


def test_missing_recording_says_how_to_record(tmp_path: Path) -> None:
    with pytest.raises(ReplayMissingError, match="make record"):
        ReplayAsker(tmp_path)(Ask("questions", "medium", "s", "u", {}))


def test_answers_that_never_validated_are_not_served_again(tmp_path: Path) -> None:
    with pytest.raises(ModelError):
        caller(tmp_path, ScriptedAsker({"review": ["nope", "still nope", "never"]})).ask("review", "u", Pair)
    good = ScriptedAsker({"review": ['{"a": 1, "b": "x"}']})
    assert caller(tmp_path, good).ask("review", "u", Pair) == Pair(a=1, b="x") and good.count("review") == 1
