"""What model calls may cost, worked out before the first one so the reader can say no."""

from dataclasses import dataclass

from explain_this.claude import MODELS
from explain_this.config import PipelineConfig
from explain_this.llm import prompt
from explain_this.tokens import estimate

# Tokens each call holds besides our prompt and the request: the shape the answer must have, and Claude Code's
# own lines. Those lines differ by version, so the highest figure leaves room for more of them.
_OVERHEAD_LIKELY = 2_000
_OVERHEAD_MOST = 6_000
# `estimate` counts 4 characters a token; code runs nearer 3.
_SAFETY = 1.35
_LONGEST = 2  # an answer may run to this many times the usual length


@dataclass(frozen=True)
class Cost:
    likely: float  # every call asked once, answering at the usual length
    highest: float  # every call asked as often as it can be, each answer at its longest

    def __add__(self, other: "Cost") -> "Cost":
        return Cost(self.likely + other.likely, self.highest + other.highest)


@dataclass(frozen=True)
class Shown:
    """The most a run may take, as the reader was told before saying yes to it."""

    calls: int
    usd: float


def ask_cost(
    pipeline: PipelineConfig, stage: str, request_tokens: int, output_tokens: int, most_asks: int = 2
) -> Cost:
    """One call, asked at most `most_asks` times: each ask after the first sends the request again with
    the answer before it and what was wrong with it."""
    model = MODELS[pipeline.tier_for(stage)]
    price_in, price_out = model.input_per_mtok, model.output_per_mtok
    ours = (estimate(prompt(stage)) + request_tokens) * _SAFETY
    once = ((_OVERHEAD_LIKELY + ours) * price_in + output_tokens * price_out) / 1e6
    longest = output_tokens * _LONGEST
    sent = most_asks * (_OVERHEAD_MOST + ours) + (most_asks - 1) * longest
    return Cost(once, (sent * price_in + most_asks * longest * price_out) / 1e6)


def price_line(calls: str, cost: Cost, limit_usd: float, at_limit: str) -> str:
    """`calls`, then the likely and the highest cost. `at_limit` says what a run stopped at the reader's
    limit leaves behind."""
    likely = f"Likely cost about ${min(cost.likely, limit_usd):.2f}"
    if cost.highest <= limit_usd:
        return f"{calls} {likely}; highest ${cost.highest:.2f}, at list prices."
    return f"{calls} {likely}; highest ${limit_usd:.2f}, at list prices: your limit, where {at_limit}."
