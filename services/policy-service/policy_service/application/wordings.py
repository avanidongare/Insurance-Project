"""Use case: clause retrieval for claim-service's coverage check (POL-BR-21…24)."""

import logging

from insurance_shared.errors import Forbidden
from insurance_shared.security.principal import Principal, Role
from policy_service.application.ports import WordingIndex
from policy_service.domain.wording import WordingSearchResult

logger = logging.getLogger(__name__)


class WordingSearchService:
    def __init__(self, index: WordingIndex) -> None:
        self._index = index

    def search(
        self, principal: Principal, *, policy_type: str, query: str, category: str | None, k: int
    ) -> WordingSearchResult:
        if principal.role is not Role.SYSTEM:  # AR-13: re-checked here, not only at the route
            raise Forbidden("Only internal services may search policy wordings.")
        result = self._index.search(policy_type, query, category, k)
        # POL-BR-23: the query is a claim narrative — never log it.
        logger.info(
            "policy wording searched",
            extra={
                "policy_type": policy_type,
                "category": category,
                "k": k,
                "hits": len(result.passages),
                "wording_version": result.wording_version,
                "caller": principal.subject,
            },
        )
        return result
