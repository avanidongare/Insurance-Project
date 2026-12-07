"""Coverage check adapters and use cases in isolation (test-scenarios #23, #24)."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Self

import httpx
import pytest

from claim_service.application.dto import SubmitClaimCommand
from claim_service.application.services import ClaimApplicationService
from claim_service.domain.entities import Claim, CoverageAssessment, CoverageVerdict, CustomerSnapshot
from claim_service.domain.errors import ClaimNotFound, CoverageCheckUnavailable
from claim_service.domain.rules import PolicySnapshot
from claim_service.infrastructure.coverage import (
    EXCERPT_CHARS,
    HttpWordingRetriever,
    RagCoverageChecker,
    RetrievedWording,
)
from insurance_ai.coverage_check import CoverageCheckAgent, PolicyClause
from insurance_shared.messaging import EventEnvelope
from insurance_shared.security import Principal, Role

NOW = datetime(2026, 6, 15, 6, 0, tzinfo=UTC)
PASSAGE = {
    "clause_id": "OD-1",
    "section": "COVER",
    "title": "Accidental damage",
    "text": "Collision damage. " * 40,
    "categories": ["COLLISION"],
    "triggers": [],
    "excludes_categories": [],
    "score": 12.5,
}


def _retriever(handler) -> HttpWordingRetriever:  # type: ignore[no-untyped-def]
    return HttpWordingRetriever(
        "http://policy:8002/", lambda: "tok", client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_http_wording_retriever_request_and_parsing() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), auth=request.headers["authorization"], body=json.loads(request.content))
        return httpx.Response(
            200, json={"policy_type": "COMPREHENSIVE", "wording_version": "PW-1", "passages": [PASSAGE]}
        )

    result = _retriever(handler).search(policy_type="COMPREHENSIVE", query="hit a pole", category="COLLISION", k=4)
    assert seen["url"] == "http://policy:8002/internal/policy-wordings/search"
    assert seen["auth"] == "Bearer tok"
    assert seen["body"] == {"policy_type": "COMPREHENSIVE", "query": "hit a pole", "category": "COLLISION", "k": 4}
    assert result.wording_version == "PW-1" and result.clauses[0].clause_id == "OD-1"


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(503),
        lambda r: httpx.Response(403, json={"type": "forbidden"}),
        lambda r: httpx.Response(200, json={"unexpected": True}),
        lambda r: httpx.Response(200, json={"wording_version": "x", "passages": [{"clause_id": "bad id!"}]}),
    ],
)
def test_http_wording_retriever_failures_become_unavailable(handler) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(CoverageCheckUnavailable):
        _retriever(handler).search(policy_type="COMPREHENSIVE", query="q", category=None, k=6)


def test_http_wording_retriever_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(CoverageCheckUnavailable):
        _retriever(handler).search(policy_type="COMPREHENSIVE", query="q", category=None, k=6)


class _VerifiedCustomers:
    """CLM-BR-37 stand-in: every claimant has VERIFIED KYC."""

    def get_customer(self, customer_id: str) -> CustomerSnapshot:
        return CustomerSnapshot(customer_id, "ACTIVE", date(2024, 1, 10), "VERIFIED")


class StaticRetriever:
    def search(self, **_: object) -> RetrievedWording:
        return RetrievedWording("PW-1", [PolicyClause.model_validate(PASSAGE)])


def test_rag_checker_maps_agent_output_with_excerpts() -> None:
    checker = RagCoverageChecker(StaticRetriever(), CoverageCheckAgent(backend="rules"))
    result = checker.check(
        claim_id="c1",
        description="I hit a pole",
        category="COLLISION",
        policy_type="COMPREHENSIVE",
        amount=Decimal("1000.00"),
        now=NOW,
    )
    assert result.verdict is CoverageVerdict.LIKELY_COVERED
    assert result.retrieved_clause_ids == ("OD-1",) and result.wording_version == "PW-1"
    cited = result.cited_clauses[0]
    assert (cited.clause_id, cited.section, cited.title) == ("OD-1", "COVER", "Accidental damage")
    assert len(cited.excerpt) <= EXCERPT_CHARS and cited.excerpt.endswith("…")
    assert result.ai_backend == "rules" and result.assessed_at == NOW


# --------------------------------------------------------------------------- use cases with in-memory fakes
POLICY = PolicySnapshot(
    "p1", "POL-2026-00000001", "c1", "ACTIVE", "COMPREHENSIVE", date(2026, 1, 1), date(2026, 12, 31),
    Decimal("500000.00"), "MH12AB1234",
)  # fmt: skip


class FakeClaims:
    def __init__(self) -> None:
        self.saved: dict[str, Claim] = {}

    def cover_totals(self, *_: object) -> tuple[Decimal, Decimal]:
        return Decimal("0.00"), Decimal("0.00")

    def exists_non_rejected(self, policy_id: str, incident_date: date) -> bool:
        return False

    def count_for_customer_since(self, customer_id: str, since: datetime) -> int:
        return 0

    def add(self, claim: Claim) -> None:
        self.saved[claim.id] = claim

    def get(self, claim_id: str) -> Claim | None:
        return self.saved.get(claim_id)


class FakeCoverage:
    def __init__(self) -> None:
        self.rows: dict[str, CoverageAssessment] = {}

    def get(self, claim_id: str) -> CoverageAssessment | None:
        return self.rows.get(claim_id)

    def save(self, assessment: CoverageAssessment) -> None:
        self.rows[assessment.claim_id] = assessment


class FakeUow:
    def __init__(self) -> None:
        self.claims, self.coverage = FakeClaims(), FakeCoverage()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def add_event(self, event: EventEnvelope) -> None:
        return None

    def commit(self) -> None:
        return None


class Gateway:
    def get_policy(self, policy_id: str) -> PolicySnapshot:
        return POLICY


class SwitchableChecker:
    def __init__(self) -> None:
        self.fail = False
        self.inner = RagCoverageChecker(StaticRetriever(), CoverageCheckAgent(backend="rules"))

    def check(self, **kwargs: object) -> CoverageAssessment:
        if self.fail:
            raise TimeoutError("policy-service slow")
        return self.inner.check(**kwargs)  # type: ignore[arg-type]


def _service(checker: SwitchableChecker | None) -> tuple[ClaimApplicationService, FakeUow]:
    uow = FakeUow()
    service = ClaimApplicationService(  # type: ignore[arg-type]
        lambda: uow,  # type: ignore[arg-type,return-value]
        Gateway(),  # type: ignore[arg-type]
        None,
        clock=lambda: NOW,
        coverage_checker=checker,
        customer_gateway=_VerifiedCustomers(),
    )
    return service, uow


def _submit(service: ClaimApplicationService) -> Claim:
    return service.submit(
        Principal("c1", Role.CUSTOMER),
        SubmitClaimCommand(
            "p1", date(2026, 6, 10), None, "Pune", "Reversed into a pole and cracked the bumper badly.",
            Decimal("18000.00"), None, False,
        ),
    )  # fmt: skip


def test_assessment_is_stored_on_submit_and_failure_is_non_blocking() -> None:
    """AC-CLM-22 / AC-CLM-25 (CLM-BR-24)."""
    checker = SwitchableChecker()
    service, uow = _service(checker)
    claim = _submit(service)
    assert uow.coverage.rows[claim.id].claim_id == claim.id

    checker.fail = True
    second = _submit(service)
    assert second.status.value == "SUBMITTED" and second.id not in uow.coverage.rows


def test_recheck_keeps_previous_on_failure_and_is_staff_only() -> None:
    """AC-CLM-25 / AC-CLM-26."""
    checker = SwitchableChecker()
    service, uow = _service(checker)
    claim = _submit(service)
    staff = Principal("adj", Role.ADJUSTER)
    previous = uow.coverage.rows[claim.id]
    checker.fail = True
    with pytest.raises(CoverageCheckUnavailable):
        service.recheck_coverage(staff, claim.id)
    assert uow.coverage.rows[claim.id] is previous
    for method in (service.get_coverage, service.recheck_coverage):
        with pytest.raises(ClaimNotFound):
            method(Principal("c1", Role.CUSTOMER), claim.id)  # owner, but not staff


def test_recheck_without_checker_is_unavailable() -> None:
    service, uow = _service(SwitchableChecker())
    claim = _submit(service)
    disabled, _ = _service(None)
    disabled._uow_factory = lambda: uow  # type: ignore[method-assign]  # same data, check disabled
    with pytest.raises(CoverageCheckUnavailable):
        disabled.recheck_coverage(Principal("adj", Role.ADJUSTER), claim.id)
