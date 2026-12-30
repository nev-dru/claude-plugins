import pytest

from explain_this.adapters import grammars
from explain_this.adapters.langs import classify, language_of


def test_language_of_by_extension_and_shebang() -> None:
    assert language_of("pkg/cart.go") == "go"
    assert language_of("src/a.tsx") == "tsx"
    assert language_of("tool", "#!/usr/bin/env python3") == "python"
    assert language_of("deploy", "#!/bin/bash") == "bash"
    assert language_of("schema.sql") == "sql"
    assert language_of("README") is None


def test_python_is_tier_1_when_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(grammars, "cached", lambda: {"python", "go"})
    assert classify("a.py").tier == 1
    assert classify("a.go").tier == 2


def test_no_tags_query_means_tier_3(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(grammars, "cached", lambda: {"sql"})
    info = classify("schema.sql")
    assert (info.language, info.tier, info.hint) == ("sql", 3, None)


def test_uncached_grammar_is_tier_3_with_hint_and_never_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    import tree_sitter_language_pack as tslp

    def boom(*_a: object, **_k: object) -> object:
        raise AssertionError("must not download or load an uncached grammar at runtime")

    monkeypatch.setattr(grammars, "cached", lambda: set[str]())
    monkeypatch.setattr(tslp, "download", boom)
    monkeypatch.setattr(tslp, "get_parser", boom)
    monkeypatch.setattr(tslp, "get_language", boom)
    info = classify("main.rs")
    assert info.tier == 3
    assert info.hint == "explain-this setup --grammars rust"
    with pytest.raises(grammars.GrammarNotCachedError):
        grammars.parser_for("rust")


def test_unknown_file_is_tier_3_without_hint() -> None:
    info = classify("notes.txt")
    assert (info.language, info.tier, info.hint) == (None, 3, None)


def test_real_cache_has_core_grammars() -> None:
    """`make test` runs `make grammars` first; this proves setup worked."""
    assert {"python", "go", "typescript"} <= grammars.cached()


def test_setup_reports_unknown_grammar_without_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import tree_sitter_language_pack as tslp

    from explain_this.cli import main

    def fail(_names: list[str]) -> int:
        raise tslp.DownloadError("Language 'nope' is not in the download manifest")

    monkeypatch.setattr(grammars, "cached", lambda: set[str]())
    monkeypatch.setattr(tslp, "download", fail)
    assert main(["setup", "--grammars", "nope"]) == 2
    assert "not in the download manifest" in capsys.readouterr().err
