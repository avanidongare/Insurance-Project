"""Integration tests: access control, downloads, integrity (AC-DOC-09, 11)."""

import hashlib
from datetime import timedelta

from insurance_shared.security import Role

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 200


def test_access_control(client, token, adjuster, known_claim, upload, clock) -> None:
    """AC-DOC-09: other customers get 404s; staff can do everything."""
    known_claim()
    known_claim("clm-b", customer_id="cust-b")
    other = token(Role.CUSTOMER, "cust-b")
    doc = upload(JPEG, "PHOTO", filename="a.jpg").json()

    unknown = upload(JPEG, "PHOTO", claim_id="clm-unknown")
    assert (unknown.status_code, unknown.json()["type"]) == (404, "claim_not_found")
    assert upload(JPEG, "PHOTO", claim_id="clm-1", headers=other).json()["type"] == "claim_not_found"
    assert client.get("/api/v1/claims/clm-1/documents", headers=other).status_code == 404
    for path in (f"/api/v1/documents/{doc['id']}", f"/api/v1/documents/{doc['id']}/content"):
        response = client.get(path, headers=other)
        assert (response.status_code, response.json()["type"]) == (404, "document_not_found")

    clock.now += timedelta(minutes=1)  # distinct upload times so list order is deterministic
    by_staff = upload(JPEG + b"\x01", "PHOTO", filename="site.jpg", headers=adjuster)
    assert by_staff.status_code == 201
    assert by_staff.json()["staff_view"]["uploaded_by"] == "adj-1"
    listed = client.get("/api/v1/claims/clm-1/documents", headers=adjuster).json()
    assert [d["id"] for d in listed] == [doc["id"], by_staff.json()["id"]]
    assert client.get(f"/api/v1/documents/{doc['id']}/content", headers=adjuster).content == JPEG
    assert client.get("/api/v1/claims/clm-1/documents").status_code == 401


def test_download_headers_and_integrity(client, customer, known_claim, upload, fir, doc_root) -> None:
    """AC-DOC-11 / DOC-BR-11."""
    known_claim()
    doc = upload(fir(), filename='evil"; filename="x.html').json()
    response = client.get(f"/api/v1/documents/{doc['id']}/content", headers=customer)
    assert response.status_code == 200
    assert response.content == fir()
    assert hashlib.sha256(response.content).hexdigest() == doc["sha256"]
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == f'attachment; filename="{doc["id"]}.pdf"'
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"

    (doc_root / "clm-1" / f"{doc['id']}.pdf").write_bytes(b"%PDF-1.4 tampered")
    tampered = client.get(f"/api/v1/documents/{doc['id']}/content", headers=customer)
    assert (tampered.status_code, tampered.json()["type"]) == (500, "document_integrity_error")


def test_probes(client, doc_root) -> None:
    assert client.get("/health").json() == {"status": "ok", "service": "document-service"}
    assert client.get("/ready").json()["status"] == "ready"
