"""HTTP adapter for customer-service's internal lookup (CLM-BR-31, CUS-BR-20; AR-02 single hop)."""

import logging
from collections.abc import Callable
from datetime import date
from urllib.parse import quote

import httpx

from claim_service.domain.entities import CustomerSnapshot
from claim_service.domain.errors import CustomerServiceUnavailable

logger = logging.getLogger(__name__)


class HttpCustomerGateway:
    """No retry: the caller treats an unavailable customer-service as a missing input, not as an error."""

    def __init__(
        self,
        base_url: str,
        token_provider: Callable[[], str],
        *,
        timeout_seconds: float = 3.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token_provider
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def get_customer(self, customer_id: str) -> CustomerSnapshot | None:
        url = f"{self._base_url}/internal/customers/{quote(customer_id, safe='')}"
        try:
            response = self._client.get(url, headers={"Authorization": f"Bearer {self._token()}"})
        except httpx.TransportError as exc:
            logger.warning("customer-service call failed", exc_info=True)
            raise CustomerServiceUnavailable() from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            level = logging.ERROR if response.status_code in (401, 403) else logging.WARNING  # 401/403: our credentials
            logger.log(level, "customer-service error", extra={"status_code": response.status_code})
            raise CustomerServiceUnavailable()
        try:
            body = response.json()
            return CustomerSnapshot(
                customer_id=body["customer_id"],
                status=body["status"],
                customer_since=date.fromisoformat(body["customer_since"]),
                kyc_status=body.get("kyc_status"),
            )
        except (KeyError, ValueError) as exc:
            logger.error("unexpected customer-service response shape", exc_info=True)
            raise CustomerServiceUnavailable() from exc

    def close(self) -> None:
        self._client.close()
