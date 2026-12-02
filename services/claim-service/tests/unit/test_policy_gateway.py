"""Unit tests for the HTTP policy gateway (test-scenario #6): CLM-BR-01, 02, 20."""

from datetime import date
from decimal import Decimal

import httpx
import pytest

from claim_service.domain.errors import PolicyServiceUnavailable
from claim_service.infrastructure.policy_gateway import HttpPolicyGateway

BODY = {
    "id": "pol-1",
    "policy_number": "POL-2026-ABCDEF12",
    "customer_id": "c1",
    "status": "ACTIVE",
    "policy_type": "COMPREHENSIVE",
    "start_date": "2026-01-01",
    "end_date": "2026-12-31",
    "sum_insured": "500000.00",
    "vehicle_registration": "MH12AB1234",
}


def _gateway(*responses: object) -> tuple[HttpPolicyGateway, list[httpx.Request]]:
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        status, body = item  # type: ignore[misc]
        return httpx.Response(status, json=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpPolicyGateway("http://policy:8002/", lambda: "sys-token", client=client), seen


def test_parses_policy_and_sends_system_token() -> None:
    gateway, seen = _gateway((200, BODY))
    snapshot = gateway.get_policy("pol-1")
    assert snapshot is not None
    assert (snapshot.status, snapshot.end_date, snapshot.sum_insured) == (
        "ACTIVE",
        date(2026, 12, 31),
        Decimal("500000.00"),
    )
    assert str(seen[0].url) == "http://policy:8002/internal/policies/pol-1"
    assert seen[0].headers["Authorization"] == "Bearer sys-token"


def test_not_found_returns_none() -> None:
    gateway, _ = _gateway((404, {"type": "policy_not_found"}))
    assert gateway.get_policy("missing") is None


def test_retries_once_on_5xx_and_connection_errors() -> None:
    gateway, seen = _gateway((503, {}), (200, BODY))
    assert gateway.get_policy("pol-1") is not None
    assert len(seen) == 2
    gateway, seen = _gateway(httpx.ConnectError("refused"), (200, BODY))
    assert gateway.get_policy("pol-1") is not None


@pytest.mark.parametrize(
    "responses",
    [
        ((500, {}), (500, {})),
        (httpx.ConnectError("refused"), httpx.ReadTimeout("slow")),
        ((403, {"type": "forbidden"}),),  # misconfigured service credentials: fail closed, no retry
        ((200, {"unexpected": True}),),
    ],
)
def test_failures_raise_service_unavailable(responses: tuple) -> None:
    gateway, _ = _gateway(*responses)
    with pytest.raises(PolicyServiceUnavailable):
        gateway.get_policy("pol-1")


def test_policy_id_is_fully_url_encoded() -> None:
    """CLM-BR-20: defence in depth behind request validation — '/' can never reach another internal path."""
    gateway, seen = _gateway((404, {}))
    gateway.get_policy("../jobs/expire-policies")
    assert seen[0].url.raw_path == b"/internal/policies/..%2Fjobs%2Fexpire-policies"
