"""Integration tests: medical documents and accident reports (AC-DOC-17..19, DOC-BR-16/17)."""

import pytest

MEDICAL = ("MEDICAL_REPORT", "HOSPITAL_BILL", "DISCHARGE_SUMMARY")
HOSPITAL_BILL = ["HOSPITAL BILL", "Hospital: Ruby Hall Clinic", "Bill No: RHC/IPD/55120", "Total: Rs. 48,500.00"]


@pytest.mark.parametrize("injury", [False, None])
@pytest.mark.parametrize("doc_type", MEDICAL)
def test_medical_documents_need_an_injury_claim(known_claim, upload, pdf, bus, doc_root, doc_type, injury) -> None:
    """AC-DOC-17: health data is collected only where it is needed (absent flag = no injury)."""
    known_claim(injury_involved=injury)
    response = upload(pdf(HOSPITAL_BILL), doc_type, filename="medical.pdf")
    assert response.status_code == 422
    assert response.json()["type"] == "medical_documents_not_applicable"
    assert bus.of_type("document.uploaded") == []
    assert not (doc_root / "clm-1").exists()


def test_medical_documents_on_injury_claim(client, adjuster, known_claim, upload, pdf, bus) -> None:
    """AC-DOC-17: accepted and validated; only the outcome leaves the service."""
    known_claim(injury_involved=True)
    response = upload(pdf(HOSPITAL_BILL), "HOSPITAL_BILL", filename="bill.pdf")
    assert response.status_code == 201, response.text
    assert response.json()["validation_status"] == "VALID"
    validated = bus.of_type("document.validated")[0].data
    assert set(validated) == {"document_id", "claim_id", "doc_type", "is_valid", "issues", "validated_by"}
    assert (validated["doc_type"], validated["is_valid"]) == ("HOSPITAL_BILL", True)
    staff = client.get(f"/api/v1/documents/{response.json()['id']}", headers=adjuster).json()["staff_view"]
    assert staff["extracted_fields"]["bill_number"] == "RHC/IPD/55120"

    summary = pdf(["DISCHARGE SUMMARY", "Hospital Name: Sahyadri Hospital", "Date of Admission: 2026-09-14",
                   "Date of Discharge: 2026-09-13"])  # fmt: skip
    bad = upload(summary, "DISCHARGE_SUMMARY", filename="ds.pdf").json()
    assert (bad["validation_status"], bad["issue_codes"]) == ("INVALID", ["DATE_INCONSISTENT"])  # AC-DOC-19


@pytest.mark.parametrize(
    ("accident_date", "registration", "status", "issues"),
    [
        ("2026-09-12", "MH12AB1234", "VALID", []),
        ("2026-09-02", "MH12AB1234", "INVALID", ["DATE_INCONSISTENT"]),
        ("2026-09-12", "KA05MN9876", "INVALID", ["REGISTRATION_MISMATCH"]),
    ],
)
def test_accident_report_validation(known_claim, upload, pdf, accident_date, registration, status, issues) -> None:
    """AC-DOC-18: allowed on any claim; checked against incident date and insured vehicle."""
    known_claim()
    report = pdf(["ACCIDENT REPORT", "Report No: PUN/HJW/AR/2026/77", f"Date of Accident: {accident_date}",
                  f"Regn No: {registration}"])  # fmt: skip
    body = upload(report, "ACCIDENT_REPORT", filename="ar.pdf").json()
    assert (body["validation_status"], body["issue_codes"]) == (status, issues)
