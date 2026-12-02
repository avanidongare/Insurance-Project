"""POL-BR-21/22: wording parsing and BM25 clause ranking (AC-POL-20..22)."""

import pytest

from policy_service.domain.wording import ClauseSection, InvalidWording
from policy_service.infrastructure.wordings import CATEGORY_BOOST, Bm25WordingIndex, load_wordings, parse_wording


def _wording(body: str, policy_type: str = "COMPREHENSIVE") -> str:
    return f"---\npolicy_type: {policy_type}\nwording_version: PW-T-1\ntitle: Test\n---\n\npreamble\n\n{body}"


def test_packaged_wordings_load() -> None:
    """AC-POL-20."""
    wordings = load_wordings()
    assert set(wordings) == {"COMPREHENSIVE", "THIRD_PARTY"}
    comp, tp = wordings["COMPREHENSIVE"], wordings["THIRD_PARTY"]
    assert comp.version == "PW-COMP-2026.1" and tp.version == "PW-TP-2026.1"
    ids = [c.clause_id for c in comp.clauses]
    assert len(ids) == len(set(ids)) and {"OD-1", "EX-1", "TP-1", "DE-1"} <= set(ids)
    od1 = next(c for c in comp.clauses if c.clause_id == "OD-1")
    assert od1.section is ClauseSection.COVER and od1.categories == ("COLLISION",)
    ex1 = next(c for c in comp.clauses if c.clause_id == "EX-1")
    assert "drunk" in ex1.triggers and "under the influence" in ex1.triggers
    ex_od = next(c for c in tp.clauses if c.clause_id == "EX-OD")
    assert "COLLISION" in ex_od.excludes_categories and "THIRD_PARTY_LIABILITY" not in ex_od.excludes_categories
    # Every COVER clause pays for something; every EXCLUSION has a way to apply.
    for wording in wordings.values():
        for clause in wording.clauses:
            if clause.section is ClauseSection.COVER:
                assert clause.categories, clause.clause_id
            if clause.section is ClauseSection.EXCLUSION:
                assert clause.triggers or clause.excludes_categories, clause.clause_id


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("## A-1 | COVER | One\ntext\n\n## A-1 | COVER | Two\ntext", "duplicate"),
        ("## A-1 | PERIL | One\ntext", "unknown section"),
        ("## A-1 | COVER | One\ncategories: FLYING\ntext", "unknown categories"),
        ("## A-1 | COVER | One\ncategories: COLLISION", "empty text"),
        ("## a 1 | COVER | One\ntext", "bad clause heading"),
        ("no clauses at all", "at least one clause"),
    ],
)
def test_wording_parser_rejects_bad_input(body: str, message: str) -> None:
    """AC-POL-20: a broken wording never loads."""
    with pytest.raises(InvalidWording, match=message):
        parse_wording(_wording(body))


def test_wording_parser_rejects_unknown_type_and_missing_front_matter() -> None:
    with pytest.raises(InvalidWording, match="unknown policy type"):
        parse_wording(_wording("## A-1 | COVER | One\ntext", policy_type="MARINE"))
    with pytest.raises(InvalidWording, match="front matter"):
        parse_wording("## A-1 | COVER | One\ntext")


def test_parser_reads_metadata_lines() -> None:
    wording = parse_wording(
        _wording(
            "## EX-9 | EXCLUSION | Racing\ntriggers: racing; speed test\nexcludes_categories: THEFT, FIRE\n"
            "Not covered while racing.\nSecond line."
        )
    )
    clause = wording.clauses[0]
    assert clause.triggers == ("racing", "speed test")
    assert clause.excludes_categories == ("THEFT", "FIRE")
    assert clause.text == "Not covered while racing. Second line."


def test_search_ranking() -> None:
    """AC-POL-21/22: type isolation, category boost, zero-score drop, k limit, determinism."""
    index = Bm25WordingIndex.from_directory()
    query = "The driver was drunk and hit a divider at night"
    result = index.search("COMPREHENSIVE", query, "COLLISION", 6)
    ids = [p.clause.clause_id for p in result.passages]
    assert result.wording_version == "PW-COMP-2026.1"
    assert ids[0] == "OD-1" and "EX-1" in ids and len(ids) <= 6
    scores = [p.score for p in result.passages]
    assert scores == sorted(scores, reverse=True) and all(s > 0 for s in scores)
    assert index.search("COMPREHENSIVE", query, "COLLISION", 6) == result  # deterministic

    assert len(index.search("COMPREHENSIVE", query, "COLLISION", 1).passages) == 1

    tp = index.search("THIRD_PARTY", "Hit a tree and the bonnet dented", "COLLISION", 6)
    tp_ids = [p.clause.clause_id for p in tp.passages]
    assert "EX-OD" in tp_ids and not {"OD-1", "OD-2"} & set(tp_ids)  # never another product's clauses

    boosted = index.search("COMPREHENSIVE", "qqq zzz", "THEFT", 6)
    assert [p.clause.clause_id for p in boosted.passages] == ["OD-3"]
    assert boosted.passages[0].score == CATEGORY_BOOST

    assert index.search("COMPREHENSIVE", "qqq zzz", None, 6).passages == ()
