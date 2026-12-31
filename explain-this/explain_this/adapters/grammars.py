"""Grammar cache control. Downloads happen only in `explain-this setup`."""

from functools import cache

import tree_sitter
import tree_sitter_language_pack as tslp
from tree_sitter_language_pack import DownloadError
from tree_sitter_language_pack.options import PackConfig

from explain_this import paths

__all__ = ["DownloadError", "GrammarNotCachedError"]


class GrammarNotCachedError(RuntimeError):
    def __init__(self, language: str) -> None:
        super().__init__(
            f"grammar for {language!r} is not cached; run: explain-this setup --grammars {language}"
        )
        self.language = language


_state = {"configured": False}


def configure() -> None:
    if not _state["configured"]:
        cache_dir = paths.grammar_cache()
        cache_dir.mkdir(parents=True, exist_ok=True)
        tslp.configure(PackConfig(cache_dir=str(cache_dir)))
        _state["configured"] = True


def cached() -> set[str]:
    configure()
    return set(tslp.downloaded_languages())


@cache
def has_tags(language: str) -> bool:
    return bool(tslp.get_tags_query(language))


def available(language: str) -> bool:
    return language in cached()


def download(languages: list[str]) -> list[str]:
    configure()
    missing = [lang for lang in languages if lang not in cached()]
    if missing:
        tslp.download(missing)
    return missing


def language_for(language: str) -> tree_sitter.Language:
    if not available(language):
        raise GrammarNotCachedError(language)
    return tslp.get_language(language)  # type: ignore[arg-type]


def parser_for(language: str) -> tree_sitter.Parser:
    if not available(language):
        raise GrammarNotCachedError(language)
    return tslp.get_parser(language)  # type: ignore[arg-type]
