import json
from pathlib import Path

from explain_this.config import PipelineConfig
from explain_this.llm import Caller
from explain_this.pipeline.concepts import change_units, clusters, map_concepts
from explain_this.pipeline.intake import Brief
from tests.model_fakes import ScriptedAsker
from tests.pipeline_fakes import APPLY, CHECKOUT, TOTAL, cite, concepts_json, key, py_shop

BRIEF = Brief("understand", "somewhat", 6)


def test_change_units_show_changed_symbols_and_old_code(tmp_path: Path) -> None:
    _, _, conn = py_shop(tmp_path)
    units = {u.key: u for u in change_units(conn)}
    assert key(conn, APPLY) in units and units[key(conn, CHECKOUT)].label.startswith("changed ")
    assert any(u.label.startswith("old code") for u in units.values())  # checkout's replaced lines
    assert not any(k.startswith("file:") for k in units)


def test_clusters_respect_the_budget() -> None:
    from explain_this.pipeline.concepts import Unit

    units = [Unit(f"{d}/f.py::x@L1", f"{d}/f.py", 1, "new code", "x = 1\n" * 40) for d in ("a", "a", "b")]
    assert [len(c) for c in clusters(units, budget=10_000)] == [3]
    assert [len(c) for c in clusters(units, budget=100)] == [1, 1, 1]  # each unit is ~70 tokens


def test_concept_map_is_cited_and_model_prereqs_are_inferred(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    data = json.loads(concepts_json(conn))
    data["concepts"][1]["prerequisites"][0]["origin"] = "parsed"  # the model may not claim this
    asker = ScriptedAsker({"concept_map": [json.dumps(data)]})
    cmap, notes = map_concepts(Caller(asker, sp, PipelineConfig()), conn, BRIEF, PipelineConfig())
    assert [c.id for c in cmap.concepts] == ["discount_rule", "discounted_checkout"] and notes == []
    pre = cmap.by_id()["discounted_checkout"].prerequisites
    assert [(p.concept_id, p.origin) for p in pre] == [("discount_rule", "inferred")]
    assert "Return at most 6 concepts" in asker.asks[0].user and key(conn, APPLY) in asker.asks[0].user


def test_call_edges_become_parsed_prerequisites(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    data = json.loads(concepts_json(conn))
    data["concepts"][1]["citations"] = [cite(conn, TOTAL, "return apply_discount(cart.subtotal(), percent)")]
    data["concepts"][1]["prerequisites"] = []
    asker = ScriptedAsker({"concept_map": [json.dumps(data)]})
    cmap, _ = map_concepts(Caller(asker, sp, PipelineConfig()), conn, BRIEF, PipelineConfig())
    assert [(p.concept_id, p.origin) for p in cmap.by_id()["discounted_checkout"].prerequisites] == [
        ("discount_rule", "parsed")
    ]
    assert cmap.by_id()["discount_rule"].prerequisites == []


def test_bad_citation_gets_one_repair_then_its_concept_is_dropped(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    bad = json.loads(concepts_json(conn))
    bad["concepts"][0]["citations"][0]["quote"] = "raise KeyError('nope')"
    asker = ScriptedAsker({"concept_map": [json.dumps(bad), json.dumps(bad)]})
    cmap, notes = map_concepts(Caller(asker, sp, PipelineConfig()), conn, BRIEF, PipelineConfig())
    assert [c.id for c in cmap.concepts] == ["discounted_checkout"]
    assert cmap.by_id()["discounted_checkout"].prerequisites == []  # its prerequisite was dropped
    assert asker.count("concept_map") == 2 and "Problems to fix" in asker.asks[1].user
    assert any("dropped concept discount_rule" in n for n in notes)


def test_large_change_is_split_and_merged(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    reply = concepts_json(conn)
    asker = ScriptedAsker({"concept_map": [lambda ask: reply]})
    small = PipelineConfig.model_construct(**{**PipelineConfig().model_dump(), "concept_budget_tokens": 60})
    cmap, _ = map_concepts(Caller(asker, sp, PipelineConfig()), conn, BRIEF, small)
    assert asker.count("concept_map") >= 2
    assert [c.id for c in cmap.concepts] == ["discount_rule", "discounted_checkout"]  # duplicates merged


def test_concept_total_is_capped_across_clusters(tmp_path: Path) -> None:
    _, sp, conn = py_shop(tmp_path)
    reply = concepts_json(conn)
    asker = ScriptedAsker({"concept_map": [lambda ask: reply]})
    small = PipelineConfig.model_construct(**{**PipelineConfig().model_dump(), "concept_budget_tokens": 60})
    cmap, notes = map_concepts(
        Caller(asker, sp, PipelineConfig()), conn, Brief("understand", "new", 1), small
    )
    assert asker.count("concept_map") >= 2 and len(cmap.concepts) == 1
    assert cmap.concepts[0].prerequisites == [] and any("over the 1-minute limit" in n for n in notes)
