from pathlib import Path

from explain_this.models import ConceptMap
from explain_this.pipeline.plan_order import order_concepts, plan_lesson, prereq_weights
from tests.pipeline_fakes import APPLY, concepts_json, key, py_shop


def cm(*concepts: dict[str, object]) -> ConceptMap:
    return ConceptMap.model_validate({"concepts": list(concepts)})


def concept(cid: str, prereqs: tuple[tuple[str, str, float], ...] = ()) -> dict[str, object]:
    return {
        "id": cid,
        "name": cid.title(),
        "kind": "concept",
        "definition": f"{cid} means something.",
        "surface_terms": [cid],
        "citations": [],
        "prerequisites": [{"concept_id": p, "origin": o, "confidence": c} for p, o, c in prereqs],
    }


POS = {"a": ("x.py", 30), "b": ("x.py", 10), "c": ("x.py", 20)}


def test_prerequisite_first_even_when_later_in_the_file() -> None:
    m = cm(concept("a"), concept("b", (("a", "parsed", 1.0),)))
    order, cut, against = order_concepts(["a", "b"], prereq_weights(m), POS)
    assert order == ["a", "b"] and cut == [] and against == [("a", "b")]


def test_without_prerequisites_source_order_wins() -> None:
    m = cm(concept("a"), concept("b"), concept("c"))
    assert order_concepts(["a", "b", "c"], prereq_weights(m), POS)[0] == ["b", "c", "a"]


def test_cycle_is_cut_at_its_weakest_edge() -> None:
    m = cm(concept("a", (("b", "inferred", 0.3),)), concept("b", (("a", "parsed", 1.0),)))
    order, cut, _ = order_concepts(["a", "b"], prereq_weights(m), POS)
    assert cut == [("b", "a")] and order == ["a", "b"]


def test_on_a_tie_the_concept_closest_to_its_prerequisite_goes_next() -> None:
    pos = {"a": ("x.py", 1), "b": ("y.py", 1), "c": ("y.py", 1)}
    m = cm(concept("a"), concept("b"), concept("c", (("a", "inferred", 0.8),)))
    assert order_concepts(["a", "b", "c"], prereq_weights(m), pos)[0] == ["a", "c", "b"]


def test_plan_for_the_fixture_change(tmp_path: Path) -> None:
    _, _, conn = py_shop(tmp_path)
    plan = plan_lesson(conn, ConceptMap.model_validate_json(concepts_json(conn)))
    s1, s2 = plan.steps
    assert (s1.id, s1.concept_id, s1.uses) == ("s1", "discount_rule", [])
    assert (s2.id, s2.introduces, s2.uses) == ("s2", ["discounted_checkout"], ["discount_rule"])
    assert s1.target_keys[0] == key(conn, APPLY)
    assert any(":L" in k for k in s2.target_keys)  # checkout's changed lines ride along with the symbol
    hunks = {r[0] for r in conn.execute("SELECT key FROM nodes WHERE kind = 'hunk'")}
    assert hunks <= {k for s in plan.steps for k in s.target_keys} | set(plan.uncovered_hunks)
    assert plan.to_dict()["steps"][0]["concept_id"] == "discount_rule"  # type: ignore[index]


def test_files_no_step_covers_are_named(tmp_path: Path) -> None:
    """A short lesson on a wide change says which changed files it leaves out."""
    from explain_this.pipeline.plan_order import uncovered_note
    from explain_this.store.queries import node_by_key

    _, _, conn = py_shop(tmp_path)
    plan = plan_lesson(conn, ConceptMap.model_validate_json(concepts_json(conn)))
    paths = sorted({str(r["path"]) for k in plan.uncovered_hunks if (r := node_by_key(conn, k)) is not None})
    assert paths, "the fixture change touches files the two concepts don't cite"
    note = uncovered_note(conn, plan)
    assert note is not None and note.startswith("not in this lesson:") and all(p in note for p in paths)
    assert uncovered_note(conn, type(plan)(plan.steps, [], [], [])) is None


def test_a_long_list_of_left_out_files_is_shortened() -> None:
    """Eleven recording files filled the terminal on the first real run: name a few, count the rest."""
    from explain_this.pipeline.plan_order import files_note

    many = [f"tests/recorded/r{i:02}.json" for i in range(11)]
    assert files_note(many) == (
        "not in this lesson: changes in 11 files: tests/recorded/r00.json, tests/recorded/r01.json, "
        "tests/recorded/r02.json and 8 more (all in work/plan.json)"
    )
    assert files_note(["a.py", "b.py"]) == "not in this lesson: changes in a.py, b.py"
    assert files_note([]) is None


def test_shallower_concepts_come_first_when_prerequisites_allow() -> None:
    def deep(cid: str, depth: int, needs: tuple[tuple[str, str, float], ...] = ()) -> dict[str, object]:
        return {**concept(cid, needs), "depth": depth}

    pos = {"detail": ("a.py", 1), "idea": ("z.py", 99), "how": ("m.py", 50)}
    m = cm(deep("detail", 3), deep("idea", 1), deep("how", 2))
    assert order_concepts(
        ["detail", "idea", "how"], prereq_weights(m), pos, depths={"detail": 3, "idea": 1, "how": 2}
    )[0] == ["idea", "how", "detail"]
    needs = cm(deep("detail", 3), deep("idea", 1, (("detail", "parsed", 1.0),)))
    assert order_concepts(["detail", "idea"], prereq_weights(needs), pos, depths={"detail": 3, "idea": 1})[
        0
    ] == ["detail", "idea"]  # a prerequisite still comes first
