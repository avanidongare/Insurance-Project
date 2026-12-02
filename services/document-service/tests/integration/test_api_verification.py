"""Integration tests: unreadable images, manual verification, status variants (AC-DOC-12, 13)."""

from fastapi.testclient import TestClient

from document_service.main import create_app

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 200


def test_unreadable_image_and_manual_verification(client, customer, adjuster, known_claim, upload, bus) -> None:
    """AC-DOC-12: no OCR -> INVALID/UNREADABLE; an adjuster's decision overrides the AI (BR-13)."""
    known_claim()
    doc = upload(JPEG, "DRIVING_LICENCE", filename="dl.jpg").json()
    assert (doc["validation_status"], doc["issue_codes"]) == ("INVALID", ["UNREADABLE"])
    url = f"/api/v1/documents/{doc['id']}/verification"

    assert (
        client.post(url, json={"is_valid": True, "note": "Checked original DL in branch"}, headers=customer).status_code
        == 403
    )
    assert client.post(url, json={"is_valid": True, "note": "ok"}, headers=adjuster).status_code == 422

    verified = client.post(url, json={"is_valid": True, "note": "Checked original DL in branch"}, headers=adjuster)
    assert verified.status_code == 200
    body = verified.json()
    assert (body["validation_status"], body["issue_codes"]) == ("VALID", [])
    assert body["staff_view"]["validated_by"] == "adj-1"
    assert body["staff_view"]["issues"][0]["code"] == "UNREADABLE"  # AI finding kept for audit
    assert body["staff_view"]["notes"][0]["note"] == "Checked original DL in branch"

    events = bus.of_type("document.validated")
    assert [(e.data["is_valid"], e.data["validated_by"]) for e in events][-1] == (True, "adj-1")
    assert client.get(f"/api/v1/documents/{doc['id']}", headers=customer).json()["staff_view"] is None


def test_status_variants(settings, clock, client, known_claim, upload, bus, customer) -> None:
    """AC-DOC-13: PHOTO valid; OTHER not validated; validator failure -> PENDING, never blocks."""
    known_claim()
    assert upload(JPEG, "PHOTO", filename="front.jpg").json()["validation_status"] == "VALID"
    other = upload(JPEG + b"\x01", "OTHER", filename="note.jpg").json()
    assert other["validation_status"] == "NOT_REQUIRED"
    validated_ids = {e.data["document_id"] for e in bus.of_type("document.validated")}
    assert other["id"] not in validated_ids

    class Broken:
        def validate(self, **_: object) -> None:
            raise RuntimeError("model down")

    settings2 = settings.model_copy(update={"database_url": settings.database_url})
    with TestClient(create_app(settings2, clock=clock, validator=Broken())) as broken_client:
        response = broken_client.post(
            "/api/v1/claims/clm-1/documents",
            files={"file": ("x.jpg", JPEG + b"\x02", "image/jpeg")},
            data={"doc_type": "INVOICE"},
            headers=customer,
        )
        assert response.status_code == 201
        assert response.json()["validation_status"] == "PENDING"
        assert broken_client.app.state.publisher.of_type("document.validated") == []
