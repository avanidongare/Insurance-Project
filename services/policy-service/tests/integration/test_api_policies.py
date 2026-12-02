"""Integration tests: purchase, access control, deactivated customers, internal lookup (AC-POL-05..09, 16, 17)."""

import re
from datetime import timedelta

from insurance_shared.messaging import EventEnvelope
from insurance_shared.security import Role


def test_purchase_success(client, customer, new_quote, bus) -> None:
    """AC-POL-05."""
    quote = new_quote(customer)
    response = client.post("/api/v1/policies", json={"quote_id": quote["id"]}, headers=customer)
    assert response.status_code == 201
    policy = response.json()
    assert response.headers["Location"] == f"/api/v1/policies/{policy['id']}"
    assert policy["status"] == "ACTIVE"
    assert (policy["start_date"], policy["end_date"], policy["inception_date"]) == (
        "2026-06-15",
        "2027-06-14",
        "2026-06-15",
    )
    assert policy["term_number"] == 1
    assert re.fullmatch(r"POL-2026-[0-9A-F]{8}", policy["policy_number"])
    assert policy["premium"] == quote["premium"]

    events = bus.of_type("policy.purchased")
    assert len(events) == 1
    assert events[0].data | {} == {
        "policy_id": policy["id"],
        "customer_id": policy["customer_id"],
        "policy_number": policy["policy_number"],
        "start_date": "2026-06-15",
        "end_date": "2027-06-14",
        "sum_insured": "500000.00",
        "policy_type": "COMPREHENSIVE",
    }
    history = client.get(f"/api/v1/policies/{policy['id']}/history", headers=customer).json()
    assert [(h["action"], h["from_status"], h["to_status"]) for h in history] == [("PURCHASED", None, "ACTIVE")]


def test_purchase_quote_rules(client, customer, token, new_quote, clock) -> None:
    """AC-POL-06."""
    quote = new_quote(customer)
    assert client.post("/api/v1/policies", json={"quote_id": quote["id"]}, headers=customer).status_code == 201
    reused = client.post("/api/v1/policies", json={"quote_id": quote["id"]}, headers=customer)
    assert (reused.status_code, reused.json()["type"]) == (409, "quote_already_used")

    someone_elses = new_quote(token(Role.CUSTOMER), vehicle={"registration_number": "KA05MN9876"})
    stolen = client.post("/api/v1/policies", json={"quote_id": someone_elses["id"]}, headers=customer)
    assert (stolen.status_code, stolen.json()["type"]) == (404, "quote_not_found")

    missing = client.post("/api/v1/policies", json={"quote_id": "does-not-exist"}, headers=customer)
    assert missing.status_code == 404

    stale = new_quote(customer, vehicle={"registration_number": "DL3CAB1234"})
    clock.advance(days=7, seconds=1)
    expired = client.post("/api/v1/policies", json={"quote_id": stale["id"]}, headers=customer)
    assert (expired.status_code, expired.json()["type"]) == (422, "quote_expired")


def test_purchase_start_date_window(client, customer, new_quote, clock) -> None:
    """AC-POL-07."""
    today = clock.today
    for offset, expected in ((-1, 422), (31, 422), (30, 201)):
        quote = new_quote(customer, vehicle={"registration_number": f"MH12AB{1000 + offset + 1:04d}"})
        response = client.post(
            "/api/v1/policies",
            json={"quote_id": quote["id"], "start_date": (today + timedelta(days=offset)).isoformat()},
            headers=customer,
        )
        assert response.status_code == expected, (offset, response.text)
        if expected == 422:
            assert response.json()["type"] == "invalid_start_date"
        else:
            assert response.json()["end_date"] == "2027-07-14"


def test_one_active_policy_per_vehicle(client, customer, new_policy, new_quote) -> None:
    """AC-POL-08: registration normalised before the uniqueness check."""
    first = new_policy(customer)
    second_quote = new_quote(customer, vehicle={"registration_number": "MH-12-AB-1234"})
    blocked = client.post("/api/v1/policies", json={"quote_id": second_quote["id"]}, headers=customer)
    assert (blocked.status_code, blocked.json()["type"]) == (409, "vehicle_already_insured")

    client.post(f"/api/v1/policies/{first['id']}/cancel", json={"reason": "sold the vehicle"}, headers=customer)
    # the failed attempt rolled back, so the same quote is still usable
    allowed = client.post("/api/v1/policies", json={"quote_id": second_quote["id"]}, headers=customer)
    assert allowed.status_code == 201


def test_access_control_and_listing(client, token, adjuster, new_policy) -> None:
    """AC-POL-09."""
    a_id, b_id = "customer-a", "customer-b"
    a, b = token(Role.CUSTOMER, a_id), token(Role.CUSTOMER, b_id)
    pa = new_policy(a)
    pb = new_policy(b, vehicle={"registration_number": "KA05MN9876"})

    for path in (f"/api/v1/policies/{pb['id']}", f"/api/v1/policies/{pb['id']}/history"):
        response = client.get(path, headers=a)
        assert (response.status_code, response.json()["type"]) == (404, "policy_not_found")
    assert client.get(f"/api/v1/policies/{pa['id']}", headers=adjuster).status_code == 200
    assert client.get(f"/api/v1/policies/{pb['id']}/history", headers=adjuster).status_code == 200

    own = client.get("/api/v1/policies", headers=a).json()
    assert [p["id"] for p in own["items"]] == [pa["id"]] and own["total"] == 1
    sneaky = client.get(f"/api/v1/policies?customer_id={b_id}", headers=a).json()  # filter ignored for customers
    assert [p["id"] for p in sneaky["items"]] == [pa["id"]]

    assert client.get("/api/v1/policies", headers=adjuster).json()["total"] == 2
    filtered = client.get(f"/api/v1/policies?customer_id={b_id}", headers=adjuster).json()
    assert [p["id"] for p in filtered["items"]] == [pb["id"]]
    assert client.get("/api/v1/policies?status=CANCELLED", headers=adjuster).json()["total"] == 0
    assert client.get("/api/v1/policies?status=BOGUS", headers=adjuster).status_code == 422
    assert client.get("/api/v1/policies?limit=1", headers=adjuster).json()["items"].__len__() == 1


def test_deactivated_customer_blocked(client, token, new_quote, new_policy, clock) -> None:
    """AC-POL-16: idempotent consumer + 403 on quote / purchase / renew."""
    headers = token(Role.CUSTOMER, "cust-deact")
    policy = new_policy(headers)
    pending_quote = new_quote(headers, vehicle={"registration_number": "TN09AB4321"})

    event = EventEnvelope.create("customer.deactivated", "customer-service", {"customer_id": "cust-deact"})
    service = client.app.state.policy_service
    assert service.handle_customer_deactivated(event) is True
    assert service.handle_customer_deactivated(event) is False  # redelivery

    quote = client.post(
        "/api/v1/quotes",
        json={
            "policy_type": "THIRD_PARTY",
            "vehicle": {
                "registration_number": "GJ01AA0001",
                "vehicle_type": "TWO_WHEELER",
                "make": "Honda",
                "model": "Activa",
                "manufacture_year": 2022,
                "engine_cc": 110,
            },
        },
        headers=headers,
    )
    assert (quote.status_code, quote.json()["type"]) == (403, "customer_deactivated")
    purchase = client.post("/api/v1/policies", json={"quote_id": pending_quote["id"]}, headers=headers)
    assert (purchase.status_code, purchase.json()["type"]) == (403, "customer_deactivated")

    clock.set_today(clock.today.replace(year=2027) - timedelta(days=10))
    renew = client.post(f"/api/v1/policies/{policy['id']}/renew", headers=headers)
    assert (renew.status_code, renew.json()["type"]) == (403, "customer_deactivated")
    assert client.get(f"/api/v1/policies/{policy['id']}", headers=headers).json()["status"] == "ACTIVE"


def test_internal_policy_lookup(client, customer, adjuster, system, new_policy) -> None:
    """AC-POL-17."""
    policy = new_policy(customer)
    response = client.get(f"/internal/policies/{policy['id']}", headers=system)
    assert response.status_code == 200
    assert response.json() == {
        "id": policy["id"],
        "policy_number": policy["policy_number"],
        "customer_id": policy["customer_id"],
        "status": "ACTIVE",
        "policy_type": "COMPREHENSIVE",
        "start_date": "2026-06-15",
        "end_date": "2027-06-14",
        "sum_insured": "500000.00",
        "vehicle_registration": "MH12AB1234",
    }
    for headers in (customer, adjuster):
        assert client.get(f"/internal/policies/{policy['id']}", headers=headers).status_code == 403
    assert client.get("/internal/policies/unknown", headers=system).status_code == 404
