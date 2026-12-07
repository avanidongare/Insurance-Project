"""FR-NOT-01/02 end to end across customer-, policy-, claim- and notification-service (AC-NOT-15).

The real services publish through their in-memory buses; the broker stand-in routes every event type that
notification-service consumes to it, exactly as the RabbitMQ bindings do in production.
"""

from datetime import UTC, datetime

from insurance_shared.clock import business_date

CUSTOMER = {
    "full_name": "Kavya Nair",
    "email": "kavya@example.com",
    "phone": "9123456781",
    "date_of_birth": "1990-07-14",
    "password": "Str0ngPassw0rd",
    "address": {"line1": "12 MG Road", "city": "Kochi", "state": "KL", "pincode": "682001"},
}


def _wire(notification_client, *producers) -> None:  # type: ignore[no-untyped-def]
    service = notification_client.app.state.notification_service
    for producer in producers:
        for event_type in service.consumed_event_types:
            producer.app.state.publisher.subscribe(event_type, service.handle_event)


def test_customer_sees_lifecycle_in_inbox(
    customer_client, policy_client, claim_client, notification_client, complete_kyc
) -> None:
    _wire(notification_client, customer_client, policy_client, claim_client)
    today = business_date(datetime.now(UTC)).isoformat()

    assert customer_client.post("/api/v1/customers", json=CUSTOMER).status_code == 201
    login = customer_client.post(
        "/api/v1/auth/token", json={"email": CUSTOMER["email"], "password": CUSTOMER["password"]}
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    complete_kyc(headers, CUSTOMER)  # FR-CUS-06: required to buy and to claim

    quote = policy_client.post(
        "/api/v1/quotes",
        headers=headers,
        json={
            "policy_type": "COMPREHENSIVE",
            "idv": "600000.00",
            "vehicle": {
                "registration_number": "KL07AB1234",
                "vehicle_type": "PRIVATE_CAR",
                "make": "Maruti",
                "model": "Baleno",
                "manufacture_year": 2023,
                "engine_cc": 1197,
            },
        },
    ).json()
    policy = policy_client.post("/api/v1/policies", headers=headers, json={"quote_id": quote["id"]}).json()

    claim = claim_client.post(
        "/api/v1/claims",
        headers=headers,
        json={
            "policy_id": policy["id"],
            "incident_date": today,
            "incident_time": "10:00",
            "has_witness": True,
            "incident_location": "MG Road, Kochi",
            "claim_amount": "20000.00",
            "description": "Scraped the left door against a pillar while parking.",
        },
    )
    assert claim.status_code == 201, claim.text

    inbox = notification_client.get("/api/v1/notifications", headers=headers)
    assert inbox.status_code == 200, inbox.text
    body = inbox.json()
    assert [n["template"] for n in body["items"]] == ["CLAIM_SUBMITTED", "POLICY_PURCHASED", "CUSTOMER_WELCOME"]
    assert body["unread_count"] == 3
    assert policy["policy_number"] in body["items"][1]["title"]
    assert claim.json()["claim_number"] in body["items"][0]["title"]
