"""End-to-end claim lifecycle across customer-, policy-, claim- and document-service (AC-CLM-20, AC-DOC-16).

* JWTs come from customer-service; claim-service calls policy-service over HTTP with its own SYSTEM token.
* The services' in-memory buses are bridged the way RabbitMQ routes events in production:
  claim.* -> document-service, document.validated -> claim-service, policy.cancelled -> claim-service.
* fraud.assessed is produced by running the real Fraud Detection Agent on claim.submitted (fraud-service stand-in).
* The FIR is a real PDF uploaded through document-service and validated by the Document Validation Agent.
"""

from datetime import UTC, datetime
from decimal import Decimal

from insurance_ai.fraud_detection import FraudAssessmentInput, FraudDetectionAgent, FraudThresholds
from insurance_shared.clock import business_date
from insurance_shared.messaging import EventEnvelope

ADMIN = {"email": "admin@insurer.example.com", "password": "Admin-Pass-123"}  # tests/conftest.py bootstrap admin
CUSTOMER = {
    "full_name": "Rahul Nair",
    "email": "rahul@example.com",
    "phone": "9988776655",
    "date_of_birth": "1985-07-21",
    "password": "Str0ngPassw0rd",
    "address": {"line1": "9 Marine Drive", "city": "Kochi", "state": "Kerala", "pincode": "682001"},
}


def _login(client, email: str, password: str) -> dict[str, str]:  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/auth/token", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _pdf(lines: list[str]) -> bytes:
    """Minimal single-page text PDF (same construction as document-service's test fixtures)."""
    ops = ["BT /F1 11 Tf 14 TL 72 760 Td", *[f"({line}) Tj T*" for line in lines], "ET"]
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _fraud_assessed(submitted: EventEnvelope) -> EventEnvelope:
    """What fraud-service will do on claim.submitted."""
    d = submitted.data
    out = (
        FraudDetectionAgent("rules", FraudThresholds())
        .assess(
            FraudAssessmentInput(
                claim_id=d["claim_id"],
                claim_amount=Decimal(d["amount"]),
                sum_insured=Decimal(d["sum_insured"]),
                policy_start_date=d["policy_start_date"],
                incident_date=d["incident_date"],
                reported_date=d["reported_date"],
                incident_time=d["incident_time"],
                prior_claims_12m=d["prior_claims_12m"],
                fir_number=d["fir_number"],
                has_witness=d["has_witness"],
                duplicate_document=False,
                description=d["description"],
                declared_category=d["category"] or "OTHER",
            )
        )
        .output
    )
    return EventEnvelope.create(
        "fraud.assessed",
        "fraud-service",
        {
            "claim_id": out.claim_id,
            "risk_score": out.risk_score,
            "risk_level": out.risk_level.value,
            "flags": sorted(out.flag_codes),
            "requires_manual_review": out.requires_manual_review,
        },
    )


def _transition(claim_client, claim_id: str, headers: dict[str, str], **body: object):  # type: ignore[no-untyped-def]
    return claim_client.post(f"/api/v1/claims/{claim_id}/transitions", headers=headers, json=body)


def test_claim_lifecycle_across_services(
    customer_client, policy_client, claim_client, document_client, complete_kyc
) -> None:
    today = business_date(datetime.now(UTC)).isoformat()
    claims = claim_client.app.state.claim_service
    documents = document_client.app.state.document_service

    # broker stand-in: route events between the services' buses
    claim_bus = claim_client.app.state.publisher
    claim_bus.subscribe("claim.submitted", documents.handle_event)
    claim_bus.subscribe("claim.status_changed", documents.handle_event)
    document_client.app.state.publisher.subscribe("document.validated", claims.handle_event)
    policy_client.app.state.publisher.subscribe("policy.cancelled", claims.handle_event)

    # customer-service: register customer, create an adjuster
    customer_client.post("/api/v1/customers", json=CUSTOMER)
    customer = _login(customer_client, CUSTOMER["email"], CUSTOMER["password"])
    complete_kyc(customer, CUSTOMER)  # FR-CUS-06: required to buy and to claim
    admin = _login(customer_client, ADMIN["email"], ADMIN["password"])
    customer_client.post(
        "/api/v1/staff",
        headers=admin,
        json={
            "display_name": "Priya Adjuster",
            "email": "priya@insurer.example.com",
            "password": "Adjust3r-Pass",
            "role": "ADJUSTER",
        },
    )
    adjuster = _login(customer_client, "priya@insurer.example.com", "Adjust3r-Pass")

    # policy-service: quote + purchase
    quote = policy_client.post(
        "/api/v1/quotes",
        headers=customer,
        json={
            "policy_type": "COMPREHENSIVE",
            "idv": "600000.00",
            "vehicle": {
                "registration_number": "KL07AB1234",
                "vehicle_type": "PRIVATE_CAR",
                "make": "Tata",
                "model": "Nexon",
                "manufacture_year": 2024,
                "engine_cc": 1199,
            },
        },
    ).json()
    policy = policy_client.post("/api/v1/policies", headers=customer, json={"quote_id": quote["id"]}).json()

    # claim-service: submit (real policy lookup over HTTP with a SYSTEM token)
    submitted = claim_client.post(
        "/api/v1/claims",
        headers=customer,
        json={
            "policy_id": policy["id"],
            "incident_date": today,
            "incident_time": "18:20",
            "incident_location": "MG Road, Kochi",
            "claim_amount": "75000.00",
            "fir_number": "KL/ERN/2026/314",
            "has_witness": True,
            "description": "Collided with a bus at the junction; front bumper, bonnet and headlamps damaged.",
        },
    )
    assert submitted.status_code == 201, submitted.text
    claim = submitted.json()
    assert (claim["status"], claim["category"], claim["fir_required"]) == ("SUBMITTED", "COLLISION", True)

    # fraud-service stand-in (delivered twice: at-least-once)
    assessed = _fraud_assessed(claim_bus.of_type("claim.submitted")[0])
    assert claims.handle_event(assessed) is True and claims.handle_event(assessed) is False
    staff_view = claim_client.get(f"/api/v1/claims/{claim['id']}", headers=adjuster).json()["staff_view"]
    assert "EARLY_CLAIM" in staff_view["fraud_flags"]  # policy bought today
    assert staff_view["fraud_review_required"] is False  # ₹75,000 and score < 70

    # BR-02: approval is blocked until a valid FIR document exists
    assert _transition(claim_client, claim["id"], adjuster, to_status="IN_REVIEW").status_code == 200
    blocked = _transition(claim_client, claim["id"], adjuster, to_status="APPROVED")
    assert blocked.json()["type"] == "fir_document_required"

    # document-service: the customer uploads the FIR PDF; the agent validates it; claim-service is told
    fir_pdf = _pdf(
        [
            "FIRST INFORMATION REPORT",
            "Police Station: Ernakulam Central",
            "FIR No: KL/ERN/2026/314",
            f"Date: {today}",
            "Vehicle KL07AB1234 damaged in collision.",
        ]
    )
    upload = document_client.post(
        f"/api/v1/claims/{claim['id']}/documents",
        headers=customer,
        files={"file": ("fir-scan.pdf", fir_pdf, "application/pdf")},
        data={"doc_type": "FIR"},
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["validation_status"] == "VALID"
    assert claim_client.get(f"/api/v1/claims/{claim['id']}", headers=customer).json()["fir_document_received"]

    # customer cancels the policy mid-claim: claim is flagged, but cover for the incident stands
    policy_client.post(f"/api/v1/policies/{policy['id']}/cancel", headers=customer, json={"reason": "sold the car"})
    assert claim_client.get(f"/api/v1/claims/{claim['id']}", headers=adjuster).json()["staff_view"]["policy_cancelled"]

    approved = _transition(claim_client, claim["id"], adjuster, to_status="APPROVED")
    assert approved.status_code == 200, approved.text
    closed = _transition(
        claim_client, claim["id"], adjuster, to_status="CLOSED", settlement_reference="NEFT-2026-77881"
    )
    assert closed.status_code == 200

    final = claim_client.get(f"/api/v1/claims/{claim['id']}", headers=customer).json()
    assert (final["status"], final["approved_amount"], final["staff_view"]) == ("CLOSED", "75000.00", None)
    timeline = claim_client.get(f"/api/v1/claims/{claim['id']}/history", headers=customer).json()
    assert [h["to_status"] for h in timeline] == ["SUBMITTED", "IN_REVIEW", "APPROVED", "CLOSED"]

    # claim.status_changed reached document-service: no more uploads to the closed claim
    late = document_client.post(
        f"/api/v1/claims/{claim['id']}/documents",
        headers=customer,
        files={"file": ("photo.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")},
        data={"doc_type": "PHOTO"},
    )
    assert (late.status_code, late.json()["type"]) == (409, "claim_closed")

    # BR-01 through the real lookup: the policy is now CANCELLED, so a new claim is refused
    again = claim_client.post(
        "/api/v1/claims",
        headers=customer,
        json={
            "policy_id": policy["id"],
            "incident_date": today,
            "incident_location": "Kochi",
            "claim_amount": "5000.00",
            "description": "Side mirror broken by a passing auto in traffic.",
        },
    )
    assert (again.status_code, again.json()["type"]) == (422, "policy_not_active")
