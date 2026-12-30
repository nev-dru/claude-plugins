"""Settings from EXPLAIN_THIS_HOME/config.toml. Every key is optional; see config.example.toml."""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from explain_this import paths

TierName = Literal["small", "medium", "large"]
STAGES = ("concept_map", "write_step", "review", "novice", "big_picture", "glossary", "questions")
MAP_STAGES = ("map_areas", "map_area")  # the change map's own calls; a lesson is written by STAGES


class ConfigError(RuntimeError):
    pass


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PipelineConfig(_Section):
    tier: TierName = "medium"
    tiers: dict[str, TierName] = {}
    max_cost_usd: float = Field(default=3.0, gt=0)
    concurrency: int = Field(default=4, ge=1, le=16)
    step_budget_tokens: int = Field(default=6000, ge=1000)
    concept_budget_tokens: int = Field(default=12000, ge=1000)

    @field_validator("tiers")
    @classmethod
    def _known_stages(cls, v: dict[str, TierName]) -> dict[str, TierName]:
        known = [*STAGES, *MAP_STAGES]
        unknown = sorted(set(v) - set(known))
        if unknown:
            raise ValueError(f"unknown stage(s) {unknown}; stages are {known}")
        return v

    def tier_for(self, stage: str) -> str:
        return self.tiers.get(stage, self.tier)


class MapConfig(_Section):
    max_areas: int = Field(default=12, ge=1, le=40)
    area_budget_tokens: int = Field(default=8000, ge=1000)
    # What a file link on the map opens: {path} is the file's absolute path, {line} its line.
    editor_url: str = "vscode://file/{path}:{line}"

    @field_validator("editor_url")
    @classmethod
    def _names_the_file(cls, v: str) -> str:
        if "{path}" not in v:
            raise ValueError("editor_url must contain {path}")
        return v


class Config(_Section):
    pipeline: PipelineConfig = PipelineConfig()
    map: MapConfig = MapConfig()
    runners: dict[str, str] = {}  # language → command with {file}


def config_path() -> Path:
    return paths.data_home() / "config.toml"


def load_config(path: Path | None = None) -> Config:
    p = path or config_path()
    if not p.exists():
        return Config()
    try:
        return Config.model_validate(tomllib.loads(p.read_text(encoding="utf-8")))
    except (tomllib.TOMLDecodeError, ValidationError) as exc:
        raise ConfigError(f"{p}: {exc}") from exc
