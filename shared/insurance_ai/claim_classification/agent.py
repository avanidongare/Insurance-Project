"""Claim Classification Agent — see agent.md."""

import re
from decimal import Decimal
from pathlib import Path

from insurance_ai.base import (
    AgentResponse,
    JSONLLMClient,
    ResponseMetadata,
    cost_usd,
    default_llm_client,
    llm_backend_name,
    load_prompt,
    resolve_backend,
    timed,
    wrap_untrusted,
)
from insurance_ai.claim_classification.schemas import (
    FIR_AMOUNT_THRESHOLD,
    LOW_SEVERITY_MAX,
    MEDIUM_SEVERITY_MAX,
    ClaimCategory,
    ClaimClassification,
    ClaimClassificationInput,
    Severity,
)

COMPONENT = "claim_classification"
_DIR = Path(__file__).parent

# (phrase, weight). Multi-word phrases carry more signal than single words.
LEXICON: dict[ClaimCategory, list[tuple[str, int]]] = {
    ClaimCategory.THEFT: [
        ("stolen", 3),
        ("theft", 3),
        ("stole", 3),
        ("broke into", 2),
        ("missing from", 2),
        ("snatched", 3),
        ("thieves", 3),
        ("thief", 3),
        ("not found where i parked", 3),
        ("parts removed", 2),
        ("chori", 3),
    ],
    ClaimCategory.FIRE: [
        ("caught fire", 4),
        ("fire", 2),
        ("burnt", 3),
        ("burned", 3),
        ("flames", 3),
        ("short circuit", 2),
        ("explosion", 3),
        ("smoke", 1),
        ("gutted", 3),
    ],
    ClaimCategory.NATURAL_CALAMITY: [
        ("flood", 3),
        ("flooded", 3),
        ("waterlogged", 3),
        ("submerged", 3),
        ("cyclone", 4),
        ("earthquake", 4),
        ("landslide", 4),
        ("hailstorm", 4),
        ("storm", 2),
        ("heavy rain", 2),
        ("tree fell", 2),
        ("water entered", 2),
    ],
    ClaimCategory.VANDALISM: [
        ("vandal", 4),
        ("vandalised", 4),
        ("vandalized", 4),
        ("riot", 4),
        ("mob", 3),
        ("keyed", 3),
        ("deliberately", 2),
        ("unknown persons", 2),
        ("miscreants", 3),
        ("protest", 2),
        ("slashed", 3),
    ],
    ClaimCategory.GLASS_DAMAGE: [
        ("windshield", 3),
        ("windscreen", 3),
        ("window glass", 3),
        ("glass cracked", 3),
        ("glass shattered", 3),
        ("rear glass", 3),
        ("crack in the glass", 3),
    ],
    ClaimCategory.THIRD_PARTY_LIABILITY: [
        ("pedestrian", 4),
        ("injured", 3),
        ("injury", 3),
        ("injuries", 3),
        ("hospitalised", 3),
        ("hospitalized", 3),
        ("knocked down", 3),
        ("third party", 3),
        ("third-party", 3),
        ("cyclist", 3),
        ("hit a person", 4),
        ("his shop", 2),
        ("their property", 2),
        ("compound wall", 2),
        ("fractured", 3),
        ("fracture", 3),
    ],
    ClaimCategory.COLLISION: [
        ("collided", 3),
        ("collision", 3),
        ("crashed", 3),
        ("rear-ended", 3),
        ("rear ended", 3),
        ("accident", 2),
        ("hit", 1),
        ("rammed", 3),
        ("dent", 2),
        ("bumper", 2),
        ("skidded", 3),
        ("pothole", 2),
        ("divider", 2),
    ],
}
PRIORITY = [
    ClaimCategory.THEFT,
    ClaimCategory.FIRE,
    ClaimCategory.NATURAL_CALAMITY,
    ClaimCategory.THIRD_PARTY_LIABILITY,
    ClaimCategory.VANDALISM,
    ClaimCategory.GLASS_DAMAGE,
    ClaimCategory.COLLISION,
]
HIGH_SEVERITY_MARKERS = (
    "total loss",
    "totally damaged",
    "injured",
    "injury",
    "hospitalised",
    "hospitalized",
    "fatal",
    "gutted",
    "completely burnt",
    "fracture",
)
_PATTERNS = {
    cat: [(re.compile(rf"(?<![a-z]){re.escape(p)}(?![a-z])"), p, w) for p, w in entries]
    for cat, entries in LEXICON.items()
}


def fir_required(amount: Decimal, category: ClaimCategory) -> bool:
    """BR-02 (+ taxonomy rule): FIR above ₹50,000, and always for theft / third-party injury."""
    return amount > FIR_AMOUNT_THRESHOLD or category in (ClaimCategory.THEFT, ClaimCategory.THIRD_PARTY_LIABILITY)


def severity_for(amount: Decimal, category: ClaimCategory, text: str) -> Severity:
    if amount > MEDIUM_SEVERITY_MAX or category is ClaimCategory.THEFT or any(m in text for m in HIGH_SEVERITY_MARKERS):
        return Severity.HIGH
    return Severity.MEDIUM if amount > LOW_SEVERITY_MAX else Severity.LOW


def ungrounded_evidence(description: str, evidence: list[str]) -> list[str]:
    haystack = description.lower()
    return [e for e in evidence if not e.strip() or e.strip().lower() not in haystack]


class ClaimClassificationAgent:
    def __init__(self, backend: str | None = None, llm: JSONLLMClient | None = None) -> None:
        self.backend = resolve_backend(backend)
        self.prompt = load_prompt(_DIR)
        self._llm = llm
        if self.backend == "claude" and self._llm is None:
            self._llm = default_llm_client()  # AI_PROVIDER / AI_MODEL (skill.md AI-PROV-01)

    def classify(self, data: ClaimClassificationInput) -> AgentResponse[ClaimClassification]:
        meta = ResponseMetadata(COMPONENT, llm_backend_name(self._llm, self.backend), self.prompt.version)
        if self.backend == "rules":
            output, meta.latency_ms = timed(lambda: self._classify_rules(data))
        else:
            output, meta.latency_ms = timed(lambda: self._classify_llm(data, meta))
        return AgentResponse(output, meta)

    # ------------------------------------------------------------------ rules backend
    def _classify_rules(self, data: ClaimClassificationInput) -> ClaimClassification:
        text = data.description.lower()
        scores: dict[ClaimCategory, int] = {}
        evidence: dict[ClaimCategory, list[str]] = {}
        for category, patterns in _PATTERNS.items():
            for pattern, phrase, weight in patterns:
                if pattern.search(text):
                    scores[category] = scores.get(category, 0) + weight
                    evidence.setdefault(category, []).append(phrase)
        if not scores:
            category, confidence = ClaimCategory.OTHER, 0.3
        else:
            best = max(scores.values())
            category = next(c for c in PRIORITY if scores.get(c) == best)
            confidence = round(min(0.95, 0.5 + best / (2 * (sum(scores.values()) or 1))), 2)
        found = evidence.get(category, [])
        return ClaimClassification(
            category=category,
            severity=severity_for(data.claim_amount, category, text),
            fir_required=fir_required(data.claim_amount, category),
            confidence=confidence,
            rationale=(
                f"Matched {category.value} indicators: {', '.join(found)}."
                if found
                else "No category indicators found; manual triage recommended."
            ),
            evidence=found[:10],
        )

    # ------------------------------------------------------------------ claude backend
    def _classify_llm(self, data: ClaimClassificationInput, meta: ResponseMetadata) -> ClaimClassification:
        assert self._llm is not None
        user = self.prompt.user_template.format(
            policy_type=data.policy_type,
            claim_amount=f"{data.claim_amount:.2f}",
            fir_provided="yes" if data.fir_number else "no",
            description_block=wrap_untrusted("claim_description", data.description),
        )
        result = self._llm.complete_json(self.prompt.system, user, ClaimClassification)
        meta.model, meta.input_tokens, meta.output_tokens = result.model, result.input_tokens, result.output_tokens
        meta.cost_usd = cost_usd(result.model, result.input_tokens, result.output_tokens)
        output = ClaimClassification.model_validate(result.data)

        bad = ungrounded_evidence(data.description, output.evidence)
        if bad:
            meta.guard_violations.append(f"ungrounded_evidence:{len(bad)}")
            output.evidence = [e for e in output.evidence if e not in bad]
        # Business rules are never delegated to the model (BR-02).
        rule_fir = fir_required(data.claim_amount, output.category)
        if output.fir_required != rule_fir:
            meta.guard_violations.append("fir_required_overridden")
            output.fir_required = rule_fir
        floor = severity_for(data.claim_amount, output.category, data.description.lower())
        order = [Severity.LOW, Severity.MEDIUM, Severity.HIGH]
        if order.index(output.severity) < order.index(floor):
            meta.guard_violations.append("severity_raised_to_rule_floor")
            output.severity = floor
        return output
