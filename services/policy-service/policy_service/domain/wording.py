"""Policy wordings: the clauses a policy type is sold on (POL-BR-21). Pure domain, no I/O."""

from dataclasses import dataclass
from enum import StrEnum

# Claim taxonomy (context/insurance-domain.md), used to tag which claims a clause concerns.
CLAIM_CATEGORIES = frozenset(
    {"COLLISION", "THEFT", "FIRE", "NATURAL_CALAMITY", "VANDALISM", "GLASS_DAMAGE", "THIRD_PARTY_LIABILITY", "OTHER"}
)
POLICY_TYPES = frozenset({"COMPREHENSIVE", "THIRD_PARTY"})


class InvalidWording(ValueError):
    """A wording file breaks POL-BR-21; raised at start-up so a bad release never serves."""


class ClauseSection(StrEnum):
    COVER = "COVER"
    EXCLUSION = "EXCLUSION"
    CONDITION = "CONDITION"
    DEDUCTIBLE = "DEDUCTIBLE"


@dataclass(frozen=True, slots=True)
class WordingClause:
    clause_id: str
    section: ClauseSection
    title: str
    text: str
    categories: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    excludes_categories: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        unknown = (set(self.categories) | set(self.excludes_categories)) - CLAIM_CATEGORIES
        if unknown:
            raise InvalidWording(f"clause {self.clause_id}: unknown categories {sorted(unknown)}")
        if not self.text.strip():
            raise InvalidWording(f"clause {self.clause_id}: empty text")

    def concerns(self, category: str | None) -> bool:
        return category is not None and (category in self.categories or category in self.excludes_categories)


@dataclass(frozen=True, slots=True)
class PolicyWording:
    policy_type: str
    version: str
    title: str
    clauses: tuple[WordingClause, ...]

    def __post_init__(self) -> None:
        if self.policy_type not in POLICY_TYPES:
            raise InvalidWording(f"unknown policy type {self.policy_type!r}")
        if not self.version or not self.clauses:
            raise InvalidWording(f"{self.policy_type}: wording needs a version and at least one clause")
        ids = [c.clause_id for c in self.clauses]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise InvalidWording(f"{self.policy_type}: duplicate clause ids {duplicates}")


@dataclass(frozen=True, slots=True)
class ClausePassage:
    clause: WordingClause
    score: float


@dataclass(frozen=True, slots=True)
class WordingSearchResult:
    policy_type: str
    wording_version: str
    passages: tuple[ClausePassage, ...]
