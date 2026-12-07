"""Unit tests for the HTTP customer gateway (test-scenario #38): CLM-BR-31, CUS-BR-20."""

from datetime import date

import httpx
import pytest

from claim_service.domain.errors import CustomerServiceUnavailable
from claim_service.infrastructure.customer_gateway import HttpCustomerGateway


def _gateway(item: object) -> tuple[HttpCustomerGateway, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if isinstance(item, Exception):
            raise item
        status, body = item  # type: ignore[misc]
        return httpx.Response(status, json=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpCustomerGateway("http://customer:8001/", lambda: "sys-token", client=client), seen


def test_ok_maps_status_and_tenure() -> None:
    gateway, seen = _gateway((200, {"customer_id": "c1", "status": "DEACTIVATED", "customer_since": "2024-01-10"}))
    snapshot = gateway.get_customer("c1")
    assert snapshot is not None
    assert (snapshot.status, snapshot.customer_since) == ("DEACTIVATED", date(2024, 1, 10))
    assert str(seen[0].url) == "http://customer:8001/internal/customers/c1"
    assert seen[0].headers["Authorization"] == "Bearer sys-token"


def test_unknown_customer_is_none() -> None:
    gateway, _ = _gateway((404, {"type": "customer_not_found"}))
    assert gateway.get_customer("nope") is None


def test_id_is_path_encoded() -> None:
    gateway, seen = _gateway((404, {}))
    gateway.get_customer("../policies/x")
    assert seen[0].url.raw_path == b"/internal/customers/..%2Fpolicies%2Fx"


@pytest.mark.parametrize(
    "item",
    [
        httpx.ConnectError("refused"),
        httpx.ReadTimeout("slow"),
        (500, {}),
        (403, {"type": "forbidden"}),
        (200, {"customer_id": "c1"}),  # unexpected shape
    ],
)
def test_failures_raise_unavailable_without_retry(item: object) -> None:
    gateway, seen = _gateway(item)
    with pytest.raises(CustomerServiceUnavailable):
        gateway.get_customer("c1")
    assert len(seen) == 1
