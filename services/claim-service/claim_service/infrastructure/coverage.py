"""Adapter: RAG coverage check = policy-service clause retrieval + insurance_ai Coverage Check Agent (CLM-BR-21..24)."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

import httpx

from claim_service.domain.entities import CitedClause, CoverageAssessment, CoverageVerdict
from claim_service.domain.errors import CoverageCheckUnavailable
from insurance_ai.coverage_check import CoverageCheckAgent, CoverageCheckInput, PolicyClause
from insurance_ai.guardrails import AIAccessRecorder, ai_access_scope

logger = logging.getLogger(__name__)
EXCERPT_CHARS = 300


@dataclass(frozen=True, slots=True)
class RetrievedWording:
    wording_version: str
    clauses: list[PolicyClause]


class WordingRetriever(Protocol):
    def search(self, *, policy_type: str, query: str, category: str | None, k: int) -> RetrievedWording: ...


class HttpWordingRetriever:
    """POST {policy-service}/internal/policy-wordings/search. Advisory path: short timeout, no retry (CLM-BR-24)."""

    def __init__(
        self,
        base_url: str,
        token_provider: Callable[[], str],
        *,
        timeout_seconds: float = 2.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/internal/policy-wordings/search"
        self._token = token_provider
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def search(self, *, policy_type: str, query: str, category: str | None, k: int) -> RetrievedWording:
        body = {"policy_type": policy_type, "query": query, "category": category, "k": k}
        try:
            response = self._client.post(self._url, json=body, headers={"Authorization": f"Bearer {self._token()}"})
        except httpx.TransportError as exc:
            raise CoverageCheckUnavailable() from exc
        if response.status_code != 200:
            logger.warning("policy wording search failed", extra={"status_code": response.status_code})
            raise CoverageCheckUnavailable()
        try:
            data: dict[str, Any] = response.json()
            return RetrievedWording(
                wording_version=str(data["wording_version"]),
                clauses=[PolicyClause.model_validate(p) for p in data["passages"]],
            )
        except (KeyError, TypeError, ValueError) as exc:
            logger.error("unexpected policy wording search response", exc_info=True)
            raise CoverageCheckUnavailable() from exc

    def close(self) -> None:
        self._client.close()


class RagCoverageChecker:
    """Implements the CoverageChecker port: retrieve top-k clauses, ask the agent, keep only grounded citations."""

    def __init__(
        self,
        retriever: WordingRetriever,
        agent: CoverageCheckAgent,
        *,
        top_k: int = 6,
        recorder: AIAccessRecorder | None = None,  # CLM-BR-40
    ) -> None:
        self._recorder = recorder
        self._retriever = retriever
        self._agent = agent
        self._top_k = top_k

    def check(
        self,
        *,
        claim_id: str,
        description: str,
        category: str | None,
        policy_type: str,
        amount: Decimal,
        now: datetime,
    ) -> CoverageAssessment:
        wording = self._retriever.search(policy_type=policy_type, query=description, category=category, k=self._top_k)
        with ai_access_scope(self._recorder, "claim", claim_id):
            response = self._agent.assess(
                CoverageCheckInput(
                    description=description,
                    category=category,
                    policy_type=policy_type,
                    claim_amount=amount,
                    clauses=wording.clauses[:12],
                )
            )
        out, meta = response.output, response.metadata
        logger.info(  # CLM-BR-26: usage only, never the description or clause text
            "coverage check completed",
            extra={
                "claim_id": claim_id,
                "verdict": out.verdict.value,
                "ai_backend": meta.backend,
                "model": meta.model,
                "input_tokens": meta.input_tokens,
                "output_tokens": meta.output_tokens,
                "cost_usd": meta.cost_usd,
                "latency_ms": meta.latency_ms,
                "clauses_retrieved": len(wording.clauses),
                "guard_violations": len(meta.guard_violations),
            },
        )
        by_id = {c.clause_id: c for c in wording.clauses}
        return CoverageAssessment(
            claim_id=claim_id,
            verdict=CoverageVerdict(out.verdict.value),
            confidence=out.confidence,
            rationale=out.rationale,
            cited_clauses=tuple(
                CitedClause(
                    clause_id=cid,
                    section=by_id[cid].section.value,
                    title=by_id[cid].title,
                    excerpt=_excerpt(by_id[cid].text),
                )
                for cid in out.cited_clauses
                if cid in by_id  # the agent's guard already enforces this; belt and braces (CLM-BR-23)
            ),
            exclusions_triggered=tuple(out.exclusions_triggered),
            evidence=tuple(out.evidence),
            retrieved_clause_ids=tuple(c.clause_id for c in wording.clauses),
            policy_type=policy_type,
            wording_version=wording.wording_version,
            ai_backend=meta.backend,
            prompt_version=meta.prompt_version,
            guard_violations=tuple(meta.guard_violations),
            assessed_at=now,
        )


def _excerpt(text: str) -> str:
    return text if len(text) <= EXCERPT_CHARS else text[: EXCERPT_CHARS - 1].rsplit(" ", 1)[0] + "…"
