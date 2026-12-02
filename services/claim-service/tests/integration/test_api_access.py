"""Integration tests: access control, staff-only fields, filters, probes (AC-CLM-16)."""

from datetime import timedelta

from insurance_shared.security import Role


def test_customer_isolation_and_staff_view(client, token, adjuster, add_policy, submit) -> None:
    a, b = token(Role.CUSTOMER, "cust-a"), token(Role.CUSTOMER, "cust-b")
    add_policy("pol-a", customer_id="cust-a")
    add_policy("pol-b", customer_id="cust-b")
    ca = submit(headers=a, policy_id="pol-a")
    cb = submit(headers=b, policy_id="pol-b")

    for path in (f"/api/v1/claims/{cb['id']}", f"/api/v1/claims/{cb['id']}/history"):
        response = client.get(path, headers=a)
        assert (response.status_code, response.json()["type"]) == (404, "claim_not_found")

    own = client.get("/api/v1/claims", headers=a).json()
    assert [c["id"] for c in own["items"]] == [ca["id"]]
    assert all(c["staff_view"] is None for c in own["items"])
    sneaky = client.get("/api/v1/claims?customer_id=cust-b", headers=a).json()
    assert [c["id"] for c in sneaky["items"]] == [ca["id"]]

    staff_list = client.get("/api/v1/claims", headers=adjuster).json()
    assert staff_list["total"] == 2
    assert all(c["staff_view"] is not None for c in staff_list["items"])
    assert "fraud_risk_score" not in str(client.get(f"/api/v1/claims/{ca['id']}", headers=a).json())


def test_staff_filters(client, adjuster, submit, transition, clock) -> None:
    small = submit()
    clock.now += timedelta(minutes=1)  # distinct submission times so "newest first" is observable
    big = submit(incident_date="2026-06-01", claim_amount="150000.00", fir_number="F/1")
    transition(small["id"], "IN_REVIEW")

    def ids(query: str) -> list[str]:
        return [c["id"] for c in client.get(f"/api/v1/claims?{query}", headers=adjuster).json()["items"]]

    assert ids("status=IN_REVIEW") == [small["id"]]
    assert ids("fraud_review_required=true") == [big["id"]]
    assert set(ids("policy_id=pol-1")) == {small["id"], big["id"]}
    assert set(ids("customer_id=cust-1")) == {small["id"], big["id"]}
    assert ids("limit=1") == [big["id"]]  # newest first
    assert client.get("/api/v1/claims?status=BOGUS", headers=adjuster).status_code == 422
    assert client.get("/api/v1/claims?policy_id=../x", headers=adjuster).status_code == 422


def test_auth_required_and_probes(client) -> None:
    assert client.get("/api/v1/claims").status_code == 401
    assert client.get("/health").json() == {"status": "ok", "service": "claim-service"}
    assert client.get("/ready").status_code == 200
    response = client.get("/api/v1/claims", headers={"X-Correlation-ID": "corr-claims-01"})
    assert response.json()["correlation_id"] == "corr-claims-01"
