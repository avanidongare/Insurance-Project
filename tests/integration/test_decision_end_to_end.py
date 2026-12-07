"""FR-CLM-08 end to end across customer-, policy-, claim-, document- and fraud-service (AC-CLM-39, AC-DOC-17).

An injured passenger: the customer files a ₹1,50,000 injury claim, uploads the FIR, the police accident report and
the hospital bill; a fraud review is cleared; the Claim Decision Agent — fed by the real customer-service lookup, the
policy snapshot, the validated medical and accident documents and the claim history — recommends ACCEPT; the adjuster
approves and the agreement is recorded. Medical documents are refused on a claim without an injury.
"""

from datetime import UTC, datetime

from insurance_shared.clock import business_date

ADMIN = {"email": "admin@insurer.example.com", "password": "Admin-Pass-123"}  # tests/conftest.py bootstrap admin

CUSTOMER = {
    "full_name": "Kavya Rao",
    "email": "kavya@example.com",
    "phone": "9811122233",
    "date_of_birth": "1990-11-05",
    "password": "Str0ngPassw0rd",
    "address": {"line1": "12 MG Road", "city": "Pune", "state": "MH", "pincode": "411001"},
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


def _wire(policy_client, claim_client, document_client, fraud_client) -> None:  # type: ignore[no-untyped-def]
    """Broker stand-in: route each event type to its consumers (docs/event-flow.md)."""
    claims = claim_client.app.state.claim_service.handle_event
    documents = document_client.app.state.document_service.handle_event
    fraud = fraud_client.app.state.fraud_service.handle_event
    routes = {
        claim_client: {"claim.submitted": [documents, fraud], "claim.status_changed": [documents]},
        document_client: {"document.validated": [claims], "document.uploaded": [fraud]},
        fraud_client: {"fraud.assessed": [claims], "fraud.review_completed": [claims]},
        policy_client: {"policy.cancelled": [claims]},
    }
    for client, table in routes.items():
        for event_type, handlers in table.items():
            for handler in handlers:
                client.app.state.publisher.subscribe(event_type, handler)


def _buy_policy(policy_client, headers: dict[str, str], registration: str) -> str:  # type: ignore[no-untyped-def]
    quote = policy_client.post(
        "/api/v1/quotes",
        headers=headers,
        json={
            "policy_type": "COMPREHENSIVE",
            "idv": "800000.00",
            "vehicle": {
                "registration_number": registration,
                "vehicle_type": "PRIVATE_CAR",
                "make": "Hyundai",
                "model": "Creta",
                "manufacture_year": 2024,
                "engine_cc": 1497,
            },
        },
    ).json()
    return policy_client.post("/api/v1/policies", headers=headers, json={"quote_id": quote["id"]}).json()["id"]


def test_injury_claim_recommendation_and_adjuster_confirmation(
    customer_client, policy_client, claim_client, document_client, fraud_client, complete_kyc
) -> None:
    _wire(policy_client, claim_client, document_client, fraud_client)
    today = business_date(datetime.now(UTC)).isoformat()

    assert customer_client.post("/api/v1/customers", json=CUSTOMER).status_code == 201
    customer = _login(customer_client, CUSTOMER["email"], CUSTOMER["password"])
    complete_kyc(customer, CUSTOMER)  # FR-CUS-06: required to buy and to claim
    admin = _login(customer_client, ADMIN["email"], ADMIN["password"])
    customer_client.post(
        "/api/v1/staff",
        headers=admin,
        json={"display_name": "Asha Adjuster", "email": "asha@insurer.example.com", "password": "Adjust3r-Pass",
              "role": "ADJUSTER"},
    )  # fmt: skip
    adjuster = _login(customer_client, "asha@insurer.example.com", "Adjust3r-Pass")
    policy_id = _buy_policy(policy_client, customer, "MH12CD4321")

    def submit(amount: str, injury: bool, description: str, policy: str = policy_id) -> dict:
        response = claim_client.post(
            "/api/v1/claims",
            headers=customer,
            json={
                "policy_id": policy,
                "incident_date": today,
                "incident_time": "09:40",
                "incident_location": "University Road, Pune",
                "claim_amount": amount,
                "fir_number": "MH/SHV/2026/552",
                "has_witness": True,
                "injury_involved": injury,
                "description": description,
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    claim = submit(
        "150000.00",
        True,
        "A bus rear-ended our car at the signal; the rear bumper and boot are crushed and my passenger was "
        "injured and treated at Ruby Hall Clinic.",
    )
    cid = claim["id"]

    def upload(lines: list[str], doc_type: str, claim_id: str = cid):  # type: ignore[no-untyped-def]
        return document_client.post(
            f"/api/v1/claims/{claim_id}/documents",
            headers=customer,
            files={"file": (f"{doc_type.lower()}.pdf", _pdf(lines), "application/pdf")},
            data={"doc_type": doc_type},
        )

    fir = ["FIRST INFORMATION REPORT", "Police Station: Shivajinagar", "FIR No: MH/SHV/2026/552", f"Date: {today}"]
    accident = ["ACCIDENT REPORT", "Report No: PUN/SHV/AR/2026/31", f"Date of Accident: {today}", "Regn No: MH12CD4321"]
    bill = ["HOSPITAL BILL", "Hospital: Ruby Hall Clinic", "Bill No: RHC/IPD/90211", "Total: Rs. 38,400.00"]
    for lines, doc_type in ((fir, "FIR"), (accident, "ACCIDENT_REPORT"), (bill, "HOSPITAL_BILL")):
        response = upload(lines, doc_type)
        assert response.status_code == 201, response.text
        assert response.json()["validation_status"] == "VALID", response.json()

    # medical documents are refused on a claim without an injury (DOC-BR-16) - second car, same customer
    second_policy = _buy_policy(policy_client, customer, "MH14EF7788")
    plain = submit("20000.00", False, "Scraped the left door against a gate while parking; paint damage only.",
                   second_policy)  # fmt: skip
    assert upload(bill, "HOSPITAL_BILL", plain["id"]).json()["type"] == "medical_documents_not_applicable"

    transition = f"/api/v1/claims/{cid}/transitions"
    assert claim_client.post(transition, headers=adjuster, json={"to_status": "IN_REVIEW"}).status_code == 200
    url = f"/api/v1/claims/{cid}/decision-recommendation"
    first = claim_client.post(url, headers=adjuster).json()
    assert first["recommendation"] == "REFER"  # ₹1,50,000: the fraud review is still open
    assert "FRAUD_REVIEW_PENDING" in {r["code"] for r in first["reasons"]}

    review = fraud_client.post(
        f"/api/v1/fraud/assessments/{cid}/review",
        headers=adjuster,
        json={"outcome": "CLEARED", "notes": "Hospital and police records match the incident."},
    )
    assert review.status_code == 200, review.text

    rec = claim_client.post(url, headers=adjuster).json()
    assert rec["recommendation"] == "ACCEPT", rec
    codes = {r["code"] for r in rec["reasons"]}
    assert {"MEDICAL_EVIDENCE_VALID", "ACCIDENT_REPORT_VALID", "FIR_DOCUMENT_VALID", "FRAUD_REVIEW_CLEARED"} <= codes
    assert rec["inputs"]["customer"]["status"] == "ACTIVE"  # real customer-service lookup
    assert rec["inputs"]["medical_documents"] == [{"doc_type": "HOSPITAL_BILL", "is_valid": True, "issues": []}]
    assert rec["inputs"]["claim_history"]["total"] == 1  # the other (non-injury) claim

    approved = claim_client.post(transition, headers=adjuster, json={"to_status": "APPROVED"})
    assert approved.status_code == 200, approved.text
    stored = claim_client.get(url, headers=adjuster).json()
    assert (stored["adjuster_decision"], stored["adjuster_agreed"]) == ("APPROVED", True)
