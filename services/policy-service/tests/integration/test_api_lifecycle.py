"""Integration tests: expiry, renewal, cancellation (AC-POL-10..15, 19)."""

from datetime import date, timedelta

from insurance_shared.security import Role

END = date(2027, 6, 14)  # end_date of a policy bought on the fixture's "today" (15 Jun 2026)


def test_read_repair_expiry(client, customer, system, new_policy, clock, bus) -> None:
    """AC-POL-10: no API returns a stale ACTIVE, and policy.expired is emitted exactly once."""
    policy = new_policy(customer)
    clock.set_today(END)
    assert client.get(f"/api/v1/policies/{policy['id']}", headers=customer).json()["status"] == "ACTIVE"

    clock.set_today(END + timedelta(days=1))
    assert client.get(f"/internal/policies/{policy['id']}", headers=system).json()["status"] == "EXPIRED"
    assert client.get(f"/api/v1/policies/{policy['id']}", headers=customer).json()["status"] == "EXPIRED"
    assert client.get("/api/v1/policies?status=EXPIRED", headers=customer).json()["total"] == 1
    assert len(bus.of_type("policy.expired")) == 1

    history = client.get(f"/api/v1/policies/{policy['id']}/history", headers=customer).json()
    assert [(h["action"], h["actor_id"]) for h in history] == [
        ("PURCHASED", history[0]["actor_id"]),
        ("EXPIRED", "system"),
    ]


def test_list_applies_expiry_before_filtering(client, customer, new_policy, clock) -> None:
    new_policy(customer)
    clock.set_today(END + timedelta(days=1))
    assert client.get("/api/v1/policies?status=ACTIVE", headers=customer).json()["total"] == 0


def test_expiry_sweep_job(client, customer, admin, system, new_policy, clock, bus) -> None:
    """AC-POL-11."""
    new_policy(customer)
    new_policy(customer, vehicle={"registration_number": "KA05MN9876"})
    clock.set_today(END + timedelta(days=1))
    assert client.post("/internal/jobs/expire-policies", headers=customer).status_code == 403
    assert client.post("/internal/jobs/expire-policies", headers=system).json() == {"expired": 2}
    assert client.post("/internal/jobs/expire-policies", headers=system).json() == {"expired": 0}
    assert client.post("/internal/jobs/expire-policies", headers=admin).json() == {"expired": 0}
    assert len(bus.of_type("policy.expired")) == 2


def test_renew_active_window(client, customer, new_policy, clock, bus) -> None:
    """AC-POL-12."""
    policy = new_policy(customer)
    clock.set_today(END - timedelta(days=31))
    early = client.post(f"/api/v1/policies/{policy['id']}/renew", headers=customer)
    assert (early.status_code, early.json()["type"]) == (422, "renewal_window_not_open")

    clock.set_today(END - timedelta(days=30))
    renewed = client.post(f"/api/v1/policies/{policy['id']}/renew", headers=customer)
    assert renewed.status_code == 200
    body = renewed.json()
    assert (body["status"], body["term_number"], body["start_date"], body["end_date"], body["inception_date"]) == (
        "ACTIVE",
        2,
        "2027-06-15",
        "2028-06-14",
        "2026-06-15",
    )
    event = bus.of_type("policy.renewed")[0]
    assert event.data["new_end_date"] == "2028-06-14" and event.data["term_number"] == 2

    again = client.post(f"/api/v1/policies/{policy['id']}/renew", headers=customer)  # window for the new term not open
    assert again.json()["type"] == "renewal_window_not_open"


def test_renew_expired_grace(client, customer, new_policy, clock) -> None:
    """AC-POL-13."""
    first = new_policy(customer)
    second = new_policy(customer, vehicle={"registration_number": "KA05MN9876"})

    clock.set_today(END + timedelta(days=90))
    renewed = client.post(f"/api/v1/policies/{first['id']}/renew", headers=customer)
    assert renewed.status_code == 200, renewed.text
    assert (renewed.json()["status"], renewed.json()["start_date"], renewed.json()["end_date"]) == (
        "ACTIVE",
        "2027-09-12",
        "2028-09-11",
    )
    history = client.get(f"/api/v1/policies/{first['id']}/history", headers=customer).json()
    assert [h["action"] for h in history] == ["PURCHASED", "EXPIRED", "RENEWED"]

    clock.set_today(END + timedelta(days=91))
    late = client.post(f"/api/v1/policies/{second['id']}/renew", headers=customer)
    assert (late.status_code, late.json()["type"]) == (422, "renewal_grace_period_elapsed")


def test_cancelled_policy_cannot_be_renewed(client, customer, new_policy, clock) -> None:
    """AC-POL-14 / BR-03."""
    policy = new_policy(customer)
    client.post(f"/api/v1/policies/{policy['id']}/cancel", json={"reason": "sold the vehicle"}, headers=customer)
    for day in (END - timedelta(days=10), END + timedelta(days=10)):
        clock.set_today(day)
        response = client.post(f"/api/v1/policies/{policy['id']}/renew", headers=customer)
        assert (response.status_code, response.json()["type"]) == (409, "policy_cancelled_cannot_renew")
    after = client.get(f"/api/v1/policies/{policy['id']}", headers=customer).json()
    assert (after["status"], after["term_number"]) == ("CANCELLED", 1)
    history = client.get(f"/api/v1/policies/{policy['id']}/history", headers=customer).json()
    assert [h["action"] for h in history] == ["PURCHASED", "CANCELLED"]


def test_cancel_rules(client, customer, token, adjuster, admin, new_policy, clock, bus) -> None:
    """AC-POL-15."""
    policy = new_policy(customer)
    url = f"/api/v1/policies/{policy['id']}/cancel"

    assert client.post(url, json={"reason": "no"}, headers=customer).status_code == 422
    assert client.post(url, json={"reason": "not mine"}, headers=token(Role.CUSTOMER)).status_code == 404
    assert client.post(url, json={"reason": "adjuster tries"}, headers=adjuster).status_code == 403

    ok = client.post(url, json={"reason": "  sold the vehicle  "}, headers=customer)
    assert ok.status_code == 200
    assert ok.json()["status"] == "CANCELLED"
    assert ok.json()["cancellation_reason"] == "sold the vehicle"
    assert ok.json()["cancelled_at"] is not None
    assert bus.of_type("policy.cancelled")[0].data["reason"] == "sold the vehicle"

    again = client.post(url, json={"reason": "once more"}, headers=customer)
    assert (again.status_code, again.json()["type"]) == (409, "policy_already_cancelled")

    other = new_policy(customer, vehicle={"registration_number": "KA05MN9876"})
    by_admin = client.post(
        f"/api/v1/policies/{other['id']}/cancel", json={"reason": "fraudulent purchase"}, headers=admin
    )
    assert by_admin.status_code == 200

    third = new_policy(customer, vehicle={"registration_number": "DL3CAB1234"})
    clock.set_today(END + timedelta(days=1))
    expired = client.post(f"/api/v1/policies/{third['id']}/cancel", json={"reason": "too late now"}, headers=customer)
    assert (expired.status_code, expired.json()["type"]) == (409, "invalid_state_transition")


def test_probes_and_correlation(client) -> None:
    """AC-POL-19."""
    assert client.get("/health").json() == {"status": "ok", "service": "policy-service"}
    assert client.get("/ready").status_code == 200
    response = client.get("/api/v1/policies", headers={"X-Correlation-ID": "corr-policy-01"})
    assert response.status_code == 401
    assert response.headers["X-Correlation-ID"] == "corr-policy-01"
    assert response.json()["correlation_id"] == "corr-policy-01"
