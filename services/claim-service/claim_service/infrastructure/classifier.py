"""Adapter: insurance_ai Claim Classification Agent -> ClaimClassifier port (CLM-BR-13)."""

from decimal import Decimal

from claim_service.domain.entities import Classification
from insurance_ai.claim_classification import ClaimClassificationAgent, ClaimClassificationInput


class AgentClaimClassifier:
    def __init__(self, backend: str | None = None) -> None:
        self._agent = ClaimClassificationAgent(backend=backend)  # AI_BACKEND env when None (rules by default)

    def classify(
        self, *, description: str, amount: Decimal, policy_type: str, fir_number: str | None
    ) -> Classification:
        response = self._agent.classify(
            ClaimClassificationInput(
                description=description, claim_amount=amount, policy_type=policy_type, fir_number=fir_number
            )
        )
        out = response.output
        return Classification(
            category=out.category.value,
            severity=out.severity.value,
            confidence=out.confidence,
            rationale=out.rationale,
            prompt_version=response.metadata.prompt_version,
            fir_recommended=out.fir_required,
        )
