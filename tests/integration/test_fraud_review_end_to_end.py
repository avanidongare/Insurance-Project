"""BR-04 end to end across customer-, policy-, claim-, document- and fraud-service (AC-FRD-13, AC-CLM-21).

A ₹1,50,000 claim needs a fraud review. The adjuster CLEARS it — then the customer uploads an FIR that was already
used on another claim. fraud-service re-assesses (v2), the clearance no longer counts, and claim approval stays
blocked until the adjuster reviews v2.
"""

from datetime import UTC, datetime

from insurance_shared.clock import business_date

ADMIN = {"email": "admin@insurer.example.com", "password": "Admin-Pass-123"}  # tests/conftest.py bootstrap admin
CUSTOMER = {
    "full_name": "Meera Iyer",
    "email": "meera@example.com",
    "phone": "9123456780",
    "date_of_birth": "1988-03-02",
    "password": "Str0ngPassw0rd",
    "address": {"line1": "4 Beach Rd", "city": "Chennai", "state": "TN", "pincode": "600001"},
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


def test_duplicate_fir_reopens_fraud_review(
    customer_client, policy_client, claim_client, document_client, fraud_client, complete_kyc
) -> None:
    today = business_date(datetime.now(UTC)).isoformat()
    _wire(policy_client, claim_client, document_client, fraud_client)

    customer_client.post("/api/v1/customers", json=CUSTOMER)
    customer = _login(customer_client, CUSTOMER["email"], CUSTOMER["password"])
    complete_kyc(customer, CUSTOMER)  # FR-CUS-06: required to buy and to claim
    admin = _login(customer_client, ADMIN["email"], ADMIN["password"])
    customer_client.post(
        "/api/v1/staff",
        headers=admin,
        json={
            "display_name": "Arjun Adjuster",
            "email": "arjun@insurer.example.com",
            "password": "Adjust3r-Pass",
            "role": "ADJUSTER",
        },
    )
    adjuster = _login(customer_client, "arjun@insurer.example.com", "Adjust3r-Pass")

    def submit(policy_id: str, amount: str) -> dict:
        response = claim_client.post(
            "/api/v1/claims",
            headers=customer,
            json={
                "policy_id": policy_id,
                "incident_date": today,
                "incident_time": "11:15",
                "has_witness": True,
                "incident_location": "Anna Salai, Chennai",
                "claim_amount": amount,
                "fir_number": "TN/CHN/2026/221",
                "description": "Rear-ended by a truck at a signal; boot, bumper and tail lamps crushed.",
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    def upload_fir(claim_id: str) -> dict:
        fir = _pdf(
            ["FIRST INFORMATION REPORT", "Police Station: Teynampet", "FIR No: TN/CHN/2026/221", f"Date: {today}"]
        )
        response = document_client.post(
            f"/api/v1/claims/{claim_id}/documents",
            headers=customer,
            files={"file": ("fir.pdf", fir, "application/pdf")},
            data={"doc_type": "FIR"},
        )
        assert response.status_code == 201, response.text
        return response.json()

    def approve(claim_id: str):  # type: ignore[no-untyped-def]
        return claim_client.post(
            f"/api/v1/claims/{claim_id}/transitions", headers=adjuster, json={"to_status": "APPROVED"}
        )

    def fraud_view(claim_id: str) -> dict:
        return fraud_client.get(f"/api/v1/fraud/assessments/{claim_id}", headers=adjuster).json()

    # claim 1: small claim on vehicle 1 with its FIR
    small = submit(_buy_policy(policy_client, customer, "TN09AB4321"), "20000.00")
    upload_fir(small["id"])

    # claim 2: ₹1,50,000 on vehicle 2 -> fraud review required (amount above threshold)
    big = submit(_buy_policy(policy_client, customer, "TN09CD8765"), "150000.00")
    assert fraud_view(big["id"])["review_status"] == "PENDING"
    queue = fraud_client.get("/api/v1/fraud/assessments?review_status=PENDING", headers=adjuster).json()
    assert [a["claim_id"] for a in queue["items"]] == [big["id"]]

    # adjuster clears assessment v1
    cleared = fraud_client.post(
        f"/api/v1/fraud/assessments/{big['id']}/review",
        headers=adjuster,
        json={"outcome": "CLEARED", "notes": "Repair estimate matches damage photos."},
    )
    assert cleared.status_code == 200
    claim_client.post(f"/api/v1/claims/{big['id']}/transitions", headers=adjuster, json={"to_status": "IN_REVIEW"})
    assert approve(big["id"]).json()["type"] == "fir_document_required"

    # the customer uploads the SAME FIR file already used on claim 1 -> duplicate -> fraud re-assessment v2
    doc = upload_fir(big["id"])
    assert doc["validation_status"] == "VALID"
    reassessed = fraud_view(big["id"])
    assert (reassessed["assessment_version"], reassessed["review_status"]) == (2, "PENDING")
    assert "DUPLICATE_DOCUMENT" in {f["code"] for f in reassessed["flags"]}
    staff = claim_client.get(f"/api/v1/claims/{big['id']}", headers=adjuster).json()["staff_view"]
    assert (staff["fraud_assessment_version"], staff["fraud_reviewed_version"]) == (2, 1)

    # the v1 clearance no longer counts (v1.2) ...
    assert approve(big["id"]).json()["type"] == "fraud_review_pending"

    # ... until the adjuster reviews v2
    fraud_client.post(
        f"/api/v1/fraud/assessments/{big['id']}/review",
        headers=adjuster,
        json={"outcome": "CLEARED", "notes": "Same FIR legitimately covers a two-vehicle pile-up."},
    )
    approved = approve(big["id"])
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"

    # the customer never sees fraud internals in either service
    assert claim_client.get(f"/api/v1/claims/{big['id']}", headers=customer).json()["staff_view"] is None
    assert fraud_client.get(f"/api/v1/fraud/assessments/{big['id']}", headers=customer).status_code == 403
