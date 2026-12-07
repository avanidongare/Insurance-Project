"""HTTP adapter for customer-service's internal lookup, used for the KYC check (POL-BR-27, CUS-BR-25; AR-02)."""

import logging
from collections.abc import Callable
from urllib.parse import quote

import httpx

from policy_service.domain.errors import CustomerServiceUnavailable

logger = logging.getLogger(__name__)


class HttpCustomerKycGateway:
    """No retry; any failure raises :class:`CustomerServiceUnavailable` so purchase/renew fail closed."""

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

    def kyc_status(self, customer_id: str) -> str | None:
        url = f"{self._base_url}/internal/customers/{quote(customer_id, safe='')}"
        try:
            response = self._client.get(url, headers={"Authorization": f"Bearer {self._token()}"})
        except httpx.TransportError as exc:
            logger.warning("customer-service call failed", exc_info=True)
            raise CustomerServiceUnavailable() from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            level = logging.ERROR if response.status_code in (401, 403) else logging.WARNING
            logger.log(level, "customer-service error", extra={"status_code": response.status_code})
            raise CustomerServiceUnavailable()
        try:
            return str(response.json()["kyc_status"])
        except (KeyError, ValueError) as exc:
            logger.error("unexpected customer-service response shape", exc_info=True)
            raise CustomerServiceUnavailable() from exc

    def close(self) -> None:
        self._client.close()
