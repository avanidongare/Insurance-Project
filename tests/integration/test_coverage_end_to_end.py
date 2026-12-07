"""RAG coverage check across services (AC-CLM-27, FR-CLM-07).

customer-service issues the JWTs; claim-service calls policy-service over HTTP with its own SYSTEM token both for
the policy lookup and for the clause search over policy-service's packaged wordings; the Coverage Check Agent
(rules backend) produces the verdict that adjusters read.
"""

from datetime import UTC, datetime

from insurance_shared.clock import business_date

CUSTOMER = {
    "full_name": "Meera Iyer",
    "email": "meera@example.com",
    "phone": "9876501234",
    "date_of_birth": "1990-02-11",
    "password": "Str0ngPassw0rd",
    "address": {"line1": "4 Lake Road", "city": "Chennai", "state": "Tamil Nadu", "pincode": "600001"},
}
ADMIN = {"email": "admin@insurer.example.com", "password": "Admin-Pass-123"}


def _login(client, email: str, password: str) -> dict[str, str]:  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/auth/token", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _buy(policy_client, headers, policy_type: str, registration: str) -> dict:  # type: ignore[no-untyped-def]
    body = {
        "policy_type": policy_type,
        "vehicle": {
            "registration_number": registration,
            "vehicle_type": "PRIVATE_CAR",
            "make": "Honda",
            "model": "City",
            "manufacture_year": 2023,
            "engine_cc": 1498,
        },
    } | ({"idv": "700000.00"} if policy_type == "COMPREHENSIVE" else {})
    quote = policy_client.post("/api/v1/quotes", headers=headers, json=body)
    assert quote.status_code == 201, quote.text
    policy = policy_client.post("/api/v1/policies", headers=headers, json={"quote_id": quote.json()["id"]})
    assert policy.status_code == 201, policy.text
    return policy.json()


def test_coverage_check_uses_real_policy_wordings(customer_client, policy_client, claim_client, complete_kyc) -> None:
    """AC-CLM-27."""
    today = business_date(datetime.now(UTC)).isoformat()
    customer_client.post("/api/v1/customers", json=CUSTOMER)
    customer = _login(customer_client, CUSTOMER["email"], CUSTOMER["password"])
    complete_kyc(customer, CUSTOMER)  # FR-CUS-06: required to buy and to claim
    admin = _login(customer_client, ADMIN["email"], ADMIN["password"])

    comprehensive = _buy(policy_client, customer, "COMPREHENSIVE", "TN09AB4321")
    third_party = _buy(policy_client, customer, "THIRD_PARTY", "TN09CD8765")

    def submit(policy: dict, description: str) -> dict:
        response = claim_client.post(
            "/api/v1/claims",
            headers=customer,
            json={
                "policy_id": policy["id"],
                "incident_date": today,
                "incident_location": "Anna Salai, Chennai",
                "description": description,
                "claim_amount": "26000.00",
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    def coverage(claim: dict) -> dict:
        response = claim_client.get(f"/api/v1/claims/{claim['id']}/coverage", headers=admin)
        assert response.status_code == 200, response.text
        return response.json()

    covered_claim = submit(comprehensive, "While parking I collided with a pillar and broke the rear bumper.")
    covered = coverage(covered_claim)
    assert covered["verdict"] == "LIKELY_COVERED"
    assert covered["wording_version"] == "PW-COMP-2026.1" and covered["policy_type"] == "COMPREHENSIVE"
    assert covered["cited_clauses"][0]["clause_id"] == "OD-1"
    assert "accidental external means" in covered["cited_clauses"][0]["excerpt"]
    assert covered["retrieved_clause_ids"][0] == "OD-1"

    own_damage = coverage(submit(third_party, "Skidded on a wet road and hit a lamp post, the bonnet is dented."))
    assert own_damage["verdict"] == "LIKELY_NOT_COVERED" and own_damage["exclusions_triggered"] == ["EX-OD"]
    assert own_damage["wording_version"] == "PW-TP-2026.1"
    assert not any(cid.startswith("OD-") for cid in own_damage["retrieved_clause_ids"])  # TP wording only

    # Customers never see it, and the claim itself carries no coverage fields (one claim per policy per day).
    assert claim_client.get(f"/api/v1/claims/{covered_claim['id']}/coverage", headers=customer).status_code == 403
    assert "coverage" not in covered_claim
