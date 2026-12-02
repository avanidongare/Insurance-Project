"""HTTP adapter for policy-service's internal lookup (AR-02 single hop, CLM-BR-01/02/20)."""

import logging
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from urllib.parse import quote

import httpx

from claim_service.domain.errors import PolicyServiceUnavailable
from claim_service.domain.rules import PolicySnapshot

logger = logging.getLogger(__name__)


class HttpPolicyGateway:
    def __init__(
        self,
        base_url: str,
        token_provider: Callable[[], str],
        *,
        timeout_seconds: float = 3.0,
        retries: int = 1,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token_provider
        self._retries = retries
        self._client = client or httpx.Client(timeout=timeout_seconds)  # CLM-BR-02: 3 s default

    def get_policy(self, policy_id: str) -> PolicySnapshot | None:
        # safe="" encodes "/" too, so an id can never address another internal path (CLM-BR-20).
        url = f"{self._base_url}/internal/policies/{quote(policy_id, safe='')}"
        for attempt in range(self._retries + 1):
            last = attempt == self._retries
            try:
                response = self._client.get(url, headers={"Authorization": f"Bearer {self._token()}"})
            except httpx.TransportError:
                logger.warning("policy-service call failed", extra={"attempt": attempt + 1}, exc_info=True)
                if last:
                    raise PolicyServiceUnavailable() from None
                continue
            if response.status_code == 404:
                return None
            if response.status_code >= 500:
                logger.warning("policy-service error", extra={"status_code": response.status_code})
                if last:
                    raise PolicyServiceUnavailable()
                continue
            if response.status_code != 200:
                # 401/403 means our service credentials are misconfigured: fail closed, alert via ERROR log.
                logger.error("policy-service rejected the request", extra={"status_code": response.status_code})
                raise PolicyServiceUnavailable()
            return self._parse(response.json())
        raise PolicyServiceUnavailable()  # pragma: no cover - loop always returns or raises

    @staticmethod
    def _parse(body: dict) -> PolicySnapshot:
        try:
            return PolicySnapshot(
                policy_id=body["id"],
                policy_number=body["policy_number"],
                customer_id=body["customer_id"],
                status=body["status"],
                policy_type=body["policy_type"],
                start_date=date.fromisoformat(body["start_date"]),
                end_date=date.fromisoformat(body["end_date"]),
                sum_insured=Decimal(body["sum_insured"]),
                vehicle_registration=body["vehicle_registration"],
            )
        except (KeyError, ValueError, ArithmeticError) as exc:
            logger.error("unexpected policy-service response shape", exc_info=True)
            raise PolicyServiceUnavailable() from exc

    def close(self) -> None:
        self._client.close()
