"""Integration tests: quotes (AC-POL-01..04)."""

from datetime import timedelta

import pytest


def test_comprehensive_quote_worked_example(client, customer, make_quote_payload, clock) -> None:
    """AC-POL-01."""
    response = client.post("/api/v1/quotes", json=make_quote_payload(), headers=customer)
    assert response.status_code == 201
    body = response.json()
    assert body["premium"] == {
        "tp_premium": "3416.00",
        "od_premium": "10000.00",
        "net_premium": "13416.00",
        "gst": "2414.88",
        "total_premium": "15830.88",
    }
    assert body["sum_insured"] == "500000.00"
    assert body["idv"] == "500000.00"
    assert body["vehicle"]["registration_number"] == "MH12AB1234"
    assert body["valid_until"].startswith((clock.now + timedelta(days=7)).date().isoformat())


def test_third_party_quote(client, customer, make_quote_payload) -> None:
    """AC-POL-02."""
    response = client.post(
        "/api/v1/quotes",
        json=make_quote_payload(
            policy_type="THIRD_PARTY", idv=None, vehicle={"vehicle_type": "TWO_WHEELER", "engine_cc": 110}
        ),
        headers=customer,
    )
    assert response.status_code == 201
    body = response.json()
    assert body["idv"] is None
    assert body["sum_insured"] == "750000.00"
    assert body["premium"]["od_premium"] == "0.00"
    assert body["premium"]["total_premium"] == "842.52"


@pytest.mark.parametrize(
    "override",
    [
        {"vehicle": {"registration_number": "NOT-A-REG"}},
        {"vehicle": {"manufacture_year": 2099}},
        {"vehicle": {"manufacture_year": 1979}},
        {"vehicle": {"engine_cc": 40}},
        {"vehicle": {"engine_cc": 9000}},
        {"vehicle": {"vehicle_type": "BUS"}},
        {"idv": None},  # COMPREHENSIVE requires IDV (POL-BR-02)
        {"idv": "5000.00"},
        {"idv": "100000000.01"},
        {"discount": "50"},  # unknown field (mass assignment)
    ],
)
def test_quote_validation_errors(client, customer, make_quote_payload, override) -> None:
    """AC-POL-03."""
    response = client.post("/api/v1/quotes", json=make_quote_payload(**override), headers=customer)
    assert response.status_code == 422, response.text
    assert response.json()["type"] == "validation_error"


def test_vehicle_age_rule(client, customer, make_quote_payload) -> None:
    """AC-POL-04: 16 years refused for COMPREHENSIVE, TP allowed; 15 years priced with factor 1.25."""
    too_old = client.post(
        "/api/v1/quotes", json=make_quote_payload(vehicle={"manufacture_year": 2010}), headers=customer
    )
    assert too_old.status_code == 422
    assert too_old.json()["type"] == "vehicle_too_old_for_comprehensive"

    tp = client.post(
        "/api/v1/quotes",
        json=make_quote_payload(policy_type="THIRD_PARTY", idv=None, vehicle={"manufacture_year": 2010}),
        headers=customer,
    )
    assert tp.status_code == 201

    fifteen = client.post(
        "/api/v1/quotes", json=make_quote_payload(idv="100000.00", vehicle={"manufacture_year": 2011}), headers=customer
    )
    assert fifteen.status_code == 201
    assert fifteen.json()["premium"]["od_premium"] == "2500.00"


def test_quote_requires_customer_role(client, adjuster, make_quote_payload) -> None:
    assert client.post("/api/v1/quotes", json=make_quote_payload()).status_code == 401
    forbidden = client.post("/api/v1/quotes", json=make_quote_payload(), headers=adjuster)
    assert forbidden.status_code == 403
    assert forbidden.json()["type"] == "forbidden"
