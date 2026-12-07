"""Cross-service flow: customer-service -> policy-service (AC-POL-16, AC-POL-18; docs/event-flow.md).

The two services run in-process with separate databases and separate in-memory buses. The bridge below plays
the role of RabbitMQ and delivers every event twice (at-least-once) to prove the consumer is idempotent.
"""

from insurance_shared.messaging import InMemoryEventBus

ADMIN_EMAIL = "admin@insurer.example.com"  # bootstrap admin configured in tests/conftest.py::customer_client
ADMIN_PASSWORD = "Admin-Pass-123"

REGISTRATION = {
    "full_name": "Meera Iyer",
    "email": "meera@example.com",
    "phone": "9123456780",
    "date_of_birth": "1988-03-02",
    "password": "Str0ngPassw0rd",
    "address": {"line1": "4 Beach Rd", "city": "Chennai", "state": "TN", "pincode": "600001"},
}
QUOTE = {
    "policy_type": "COMPREHENSIVE",
    "vehicle": {
        "registration_number": "TN09AB4321",
        "vehicle_type": "PRIVATE_CAR",
        "make": "Hyundai",
        "model": "i20",
        "manufacture_year": 2024,
        "engine_cc": 1197,
    },
    "idv": "650000.00",
}


def _login(client, email: str, password: str) -> dict[str, str]:  # type: ignore[no-untyped-def]
    token = client.post("/api/v1/auth/token", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_customer_token_buys_policy_and_deactivation_propagates(customer_client, policy_client, complete_kyc) -> None:
    customer_bus: InMemoryEventBus = customer_client.app.state.publisher
    policy_service = policy_client.app.state.policy_service
    delivered: list[bool] = []

    def bridge(event):  # type: ignore[no-untyped-def]
        delivered.append(policy_service.handle_customer_deactivated(event))
        delivered.append(policy_service.handle_customer_deactivated(event))  # duplicate delivery

    customer_bus.subscribe("customer.deactivated", bridge)

    # AC-POL-18: a JWT issued by customer-service is accepted by policy-service.
    customer_id = customer_client.post("/api/v1/customers", json=REGISTRATION).json()["id"]
    headers = _login(customer_client, REGISTRATION["email"], REGISTRATION["password"])
    complete_kyc(headers, REGISTRATION)  # FR-CUS-06: required to buy and to claim
    quote = policy_client.post("/api/v1/quotes", json=QUOTE, headers=headers)
    assert quote.status_code == 201, quote.text
    policy = policy_client.post("/api/v1/policies", json={"quote_id": quote.json()["id"]}, headers=headers)
    assert policy.status_code == 201
    assert policy.json()["customer_id"] == customer_id

    # Admin deactivates the customer in customer-service; the event reaches policy-service (once).
    admin = _login(customer_client, ADMIN_EMAIL, ADMIN_PASSWORD)
    assert customer_client.post(f"/api/v1/customers/{customer_id}/deactivate", headers=admin).status_code == 200
    assert delivered == [True, False]

    # AC-POL-16: the still-valid token can no longer quote; the existing policy is untouched.
    blocked = policy_client.post("/api/v1/quotes", json=QUOTE, headers=headers)
    assert (blocked.status_code, blocked.json()["type"]) == (403, "customer_deactivated")
    existing = policy_client.get(f"/api/v1/policies/{policy.json()['id']}", headers=headers)
    assert existing.json()["status"] == "ACTIVE"
