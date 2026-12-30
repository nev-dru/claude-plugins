"""Record one live pipeline run over the py_shop fixture into tests/recorded/py_shop (`make record`).
Spends real model calls: about 35 (a concept map; a write, a review and a novice pass per
step, again for each rewrite; the big picture, questions and glossary), ~1-2 minutes.
The recordings hold only fixture code, so they may be committed."""

import os
import tempfile
from pathlib import Path

RECORDED = Path(__file__).parent / "recorded" / "py_shop"


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["EXPLAIN_THIS_HOME"] = str(Path(tmp) / "home")
        from explain_this.claude import ClaudeAsker
        from explain_this.config import Config
        from explain_this.llm import Caller, RecordingAsker
        from explain_this.paths import store_path
        from explain_this.pipeline.intake import Intake, scope_of
        from explain_this.pipeline.run import run_lesson
        from tests.repo_builder import build_repo

        for old in RECORDED.glob("*.json"):
            old.unlink()
        repo = build_repo("py_shop", Path(tmp))
        cfg = Config()
        caller = Caller(
            RecordingAsker(ClaudeAsker(), RECORDED), store_path(repo), cfg.pipeline, use_cache=False
        )
        run_lesson(
            Intake(repo, None, "understand", "somewhat", 6, "py-shop"), scope_of(repo, None), caller, cfg
        )
    print(f"recorded {len(list(RECORDED.glob('*.json')))} answers in {RECORDED}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
