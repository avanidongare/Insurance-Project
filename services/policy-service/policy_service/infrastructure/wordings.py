"""Wording files -> domain objects, and the BM25 clause index behind POST /internal/policy-wordings/search."""

import re
from collections.abc import Mapping
from pathlib import Path

from insurance_ai.retrieval import Bm25Index
from policy_service.domain.errors import WordingUnavailable
from policy_service.domain.wording import (
    ClausePassage,
    ClauseSection,
    InvalidWording,
    PolicyWording,
    WordingClause,
    WordingSearchResult,
)

WORDINGS_DIR = Path(__file__).resolve().parents[1] / "wordings"
CATEGORY_BOOST = 5.0  # POL-BR-22: fixed boost for clauses that concern the claim's category
_HEADER = re.compile(r"^##\s+([A-Z0-9-]{1,20})\s*\|\s*([A-Z]+)\s*\|\s*(.+?)\s*$")
_META = re.compile(r"^(categories|triggers|excludes_categories):\s*(.*)$")


def _front_matter(text: str) -> tuple[dict[str, str], str]:
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if not match:
        raise InvalidWording("wording file has no front matter")
    pairs = (line.split(":", 1) for line in match.group(1).splitlines() if ":" in line)
    meta = {key.strip(): value.strip() for key, value in pairs}
    return meta, text[match.end() :]


def parse_wording(text: str) -> PolicyWording:
    meta, body = _front_matter(text)
    clauses: list[WordingClause] = []
    blocks = re.split(r"^(?=## )", body, flags=re.MULTILINE)
    for block in blocks:
        lines = block.strip().splitlines()
        if not lines or not lines[0].startswith("## "):
            continue  # preamble
        header = _HEADER.match(lines[0])
        if not header:
            raise InvalidWording(f"bad clause heading: {lines[0]!r}")
        clause_id, section, title = header.groups()
        if section not in ClauseSection.__members__:
            raise InvalidWording(f"clause {clause_id}: unknown section {section!r}")
        fields: dict[str, tuple[str, ...]] = {}
        rest = lines[1:]
        while rest and (m := _META.match(rest[0].strip())):
            separator = ";" if m.group(1) == "triggers" else ","
            fields[m.group(1)] = tuple(v.strip() for v in m.group(2).split(separator) if v.strip())
            rest = rest[1:]
        clauses.append(
            WordingClause(
                clause_id=clause_id,
                section=ClauseSection(section),
                title=title,
                text=" ".join(line.strip() for line in rest if line.strip()),
                categories=fields.get("categories", ()),
                triggers=fields.get("triggers", ()),
                excludes_categories=fields.get("excludes_categories", ()),
            )
        )
    return PolicyWording(
        policy_type=meta.get("policy_type", ""),
        version=meta.get("wording_version", ""),
        title=meta.get("title", ""),
        clauses=tuple(clauses),
    )


def wordings_by_type(wordings: list[PolicyWording]) -> dict[str, PolicyWording]:
    by_type = {w.policy_type: w for w in wordings}
    if len(by_type) != len(wordings):
        raise InvalidWording("more than one wording file for the same policy type")
    return by_type


def load_wordings(directory: Path = WORDINGS_DIR) -> dict[str, PolicyWording]:
    return wordings_by_type([parse_wording(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("*.md"))])


class Bm25WordingIndex:
    """One BM25 index per policy type, so a search can never return another product's clauses (POL-BR-22)."""

    def __init__(self, wordings: Mapping[str, PolicyWording]) -> None:
        self._wordings = dict(wordings)
        self._indexes = {
            policy_type: Bm25Index([f"{c.title} {c.text} {' '.join(c.triggers)}" for c in wording.clauses])
            for policy_type, wording in self._wordings.items()
        }

    @classmethod
    def from_directory(cls, directory: Path = WORDINGS_DIR) -> "Bm25WordingIndex":
        return cls(load_wordings(directory))

    @property
    def versions(self) -> dict[str, str]:
        return {t: w.version for t, w in self._wordings.items()}

    def search(self, policy_type: str, query: str, category: str | None, k: int) -> WordingSearchResult:
        wording = self._wordings.get(policy_type)
        if wording is None:
            raise WordingUnavailable(f"No policy wording is loaded for {policy_type}.")
        scored = []
        for position, (clause, score) in enumerate(
            zip(wording.clauses, self._indexes[policy_type].scores(query), strict=True)
        ):
            total = score + (CATEGORY_BOOST if clause.concerns(category) else 0.0)
            if total > 0:
                scored.append((-total, position, ClausePassage(clause, round(total, 4))))
        scored.sort(key=lambda item: (item[0], item[1]))
        return WordingSearchResult(policy_type, wording.version, tuple(p for _, _, p in scored[:k]))
