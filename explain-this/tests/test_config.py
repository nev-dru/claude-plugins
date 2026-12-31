from pathlib import Path

import pytest

from explain_this.config import Config, ConfigError, PipelineConfig, load_config
from tests.platforms import runs_a_check


def test_missing_file_gives_defaults(tmp_path: Path) -> None:
    cfg = load_config(tmp_path / "nope.toml")
    assert cfg == Config()
    assert cfg.pipeline.tier_for("write_step") == "medium" and cfg.pipeline.max_cost_usd == 3.0


def test_per_stage_tier_and_runners(tmp_path: Path) -> None:
    f = tmp_path / "config.toml"
    f.write_text(
        '[pipeline]\ntier = "small"\n[pipeline.tiers]\nreview = "large"\n[runners]\nruby = "ruby {file}"\n'
    )
    cfg = load_config(f)
    assert cfg.pipeline.tier_for("review") == "large" and cfg.pipeline.tier_for("questions") == "small"
    assert cfg.runners == {"ruby": "ruby {file}"}


@pytest.mark.parametrize(
    "text",
    [
        '[pipeline]\ntier = "huge"\n',
        '[pipeline.tiers]\nwrite = "small"\n',
        "[pipeline]\nbogus = 1\n",
        "not toml [",
    ],
)
def test_bad_config_names_the_file(tmp_path: Path, text: str) -> None:
    f = tmp_path / "config.toml"
    f.write_text(text)
    with pytest.raises(ConfigError, match=r"config\.toml"):
        load_config(f)


def test_default_path_is_under_explain_home(_explain_home: Path) -> None:
    (_explain_home / "config.toml").parent.mkdir(parents=True, exist_ok=True)
    (_explain_home / "config.toml").write_text("[pipeline]\nconcurrency = 2\n")
    assert load_config().pipeline == PipelineConfig(concurrency=2)


@runs_a_check
def test_build_uses_config_runners(tmp_path: Path, _explain_home: Path) -> None:
    import json

    from explain_this.cli import main
    from tests.lesson_factory import make_store_and_lesson

    repo, _, lesson, concepts = make_store_and_lesson(tmp_path)
    q = lesson["questions"][0]  # type: ignore[index]
    q["check"] = {"language": "ruby", "code": "exit 0\n"}
    (tmp_path / "lesson.json").write_text(json.dumps(lesson))
    (tmp_path / "concepts.json").write_text(json.dumps(concepts))
    _explain_home.mkdir(parents=True, exist_ok=True)
    (_explain_home / "config.toml").write_text(
        '[runners]\nruby = "sh -c \'test \\"$EXPLAIN_ANSWER\\" = a\' {file}"\n'
    )
    assert main(["adapt", "--repo", str(repo)]) == 0
    out = tmp_path / "report.json"
    assert main(["verify", str(tmp_path / "lesson.json"), "--repo", str(repo), "--json", str(out)]) == 0
    assert json.loads(out.read_text())["verified_questions"] == [
        "q1"
    ]  # only the config's runner can prove it
