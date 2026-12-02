"""Integration tests: upload, validation, limits, duplicates (AC-DOC-01..08, 10)."""

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


def test_upload_valid_fir(client, adjuster, known_claim, upload, fir, bus, doc_root) -> None:
    """AC-DOC-01."""
    known_claim()
    response = upload(fir())
    assert response.status_code == 201, response.text
    doc = response.json()
    assert response.headers["Location"] == f"/api/v1/documents/{doc['id']}"
    assert (doc["content_type"], doc["validation_status"], doc["issue_codes"]) == ("application/pdf", "VALID", [])
    assert doc["staff_view"] is None
    assert (doc_root / "clm-1" / f"{doc['id']}.pdf").read_bytes() == fir()

    uploaded = bus.of_type("document.uploaded")[0].data
    assert uploaded == {
        "document_id": doc["id"],
        "claim_id": "clm-1",
        "customer_id": "cust-1",
        "doc_type": "FIR",
        "sha256": doc["sha256"],
        "duplicate_document": False,
    }
    validated = bus.of_type("document.validated")[0].data
    assert (validated["is_valid"], validated["doc_type"], validated["issues"]) == (True, "FIR", [])
    assert validated["validated_by"].startswith("ai:document-validation-v")

    staff = client.get(f"/api/v1/documents/{doc['id']}", headers=adjuster).json()["staff_view"]
    assert staff["extracted_fields"]["fir_number"] == "MH/AND/2026/1182"
    assert staff["detected_type"] == "FIR"


def test_upload_invalid_fir(known_claim, upload, fir, bus) -> None:
    """AC-DOC-02: missing FIR number; FIR dated before the incident."""
    known_claim()
    missing = upload(fir(fir_number=None)).json()
    assert (missing["validation_status"], missing["issue_codes"]) == ("INVALID", ["MISSING_REQUIRED_FIELD"])
    early = upload(fir(fir_date="2026-09-01")).json()
    assert (early["validation_status"], early["issue_codes"]) == ("INVALID", ["DATE_INCONSISTENT"])
    assert [e.data["is_valid"] for e in bus.of_type("document.validated")] == [False, False]


def test_rc_registration_cross_check(known_claim, upload, pdf) -> None:
    """AC-DOC-03."""
    known_claim()
    other = pdf(["REGISTRATION CERTIFICATE", "Regn. No: KA 05 MN 9876", "Chassis No: MA3FJEB1S00999999"])
    mismatch = upload(other, "REGISTRATION_CERTIFICATE", filename="rc.pdf").json()
    assert mismatch["issue_codes"] == ["REGISTRATION_MISMATCH"]
    own = pdf(["REGISTRATION CERTIFICATE", "Regn. No: MH-12-AB-1234", "Owner: Asha Verma"])
    assert upload(own, "REGISTRATION_CERTIFICATE", filename="rc2.pdf").json()["validation_status"] == "VALID"


def test_content_type_by_magic_bytes(known_claim, upload) -> None:
    """AC-DOC-04: the client's name and Content-Type are ignored."""
    known_claim()
    for content in (b"MZ\x90\x00 this is an exe", b"GIF89a" + b"\x00" * 50, b"plain text pretending"):
        response = upload(content, "PHOTO", filename="photo.pdf", client_type="application/pdf")
        assert (response.status_code, response.json()["type"]) == (415, "unsupported_media_type")
    disguised = upload(PNG, "PHOTO", filename="photo.pdf", client_type="application/pdf")
    assert disguised.status_code == 201
    assert disguised.json()["content_type"] == "image/png"


def test_size_limits(known_claim, upload, settings) -> None:
    """AC-DOC-05: empty, at the limit, one byte over."""
    known_claim()
    empty = upload(b"", "PHOTO", filename="e.jpg")
    assert (empty.status_code, empty.json()["type"]) == (422, "empty_file")
    limit = settings.max_upload_bytes
    at_limit = upload(JPEG + b"\x01" * (limit - len(JPEG)), "PHOTO", filename="max.jpg")
    assert at_limit.status_code == 201 and at_limit.json()["size_bytes"] == limit
    over = upload(JPEG + b"\x02" * (limit - len(JPEG) + 1), "PHOTO", filename="big.jpg")
    assert (over.status_code, over.json()["type"]) == (413, "file_too_large")
    way_over = upload(JPEG + b"\x03" * (limit * 3), "PHOTO", filename="huge.jpg")  # rejected on Content-Length
    assert way_over.status_code == 413


def test_filename_is_never_a_path(known_claim, upload, doc_root) -> None:
    """AC-DOC-06."""
    known_claim()
    # control characters are covered by unit tests (httpx percent-encodes them in multipart filenames)
    doc = upload(JPEG, "PHOTO", filename="../../../etc/passwd.jpg").json()
    assert doc["original_filename"] == "passwd.jpg"
    stored = sorted(p.relative_to(doc_root).as_posix() for p in doc_root.rglob("*") if p.is_file())
    assert stored == [f"clm-1/{doc['id']}.jpg"]


def test_duplicates(client, adjuster, known_claim, upload, fir, bus) -> None:
    """AC-DOC-07: same claim -> 409; another claim -> accepted and flagged."""
    known_claim()
    known_claim("clm-2")
    first = upload(fir())
    assert first.status_code == 201
    again = upload(fir())
    assert (again.status_code, again.json()["type"]) == (409, "document_already_uploaded")
    elsewhere = upload(fir(), claim_id="clm-2")
    assert elsewhere.status_code == 201
    staff = client.get(f"/api/v1/documents/{elsewhere.json()['id']}", headers=adjuster).json()["staff_view"]
    assert staff["duplicate_document"] is True
    assert [e.data["duplicate_document"] for e in bus.of_type("document.uploaded")] == [False, True]


def test_document_limit(known_claim, upload) -> None:
    """AC-DOC-08 (limit configured to 5 in tests)."""
    known_claim()
    for i in range(5):
        assert upload(JPEG + bytes([i]), "PHOTO", filename=f"p{i}.jpg").status_code == 201
    response = upload(JPEG + b"\xff", "PHOTO", filename="p6.jpg")
    assert (response.status_code, response.json()["type"]) == (422, "document_limit_reached")


def test_closed_claim_blocks_upload(client, customer, known_claim, upload, deliver) -> None:
    """AC-DOC-10."""
    known_claim()
    doc = upload(JPEG, "PHOTO", filename="before.jpg").json()
    deliver("claim.status_changed", claim_id="clm-1", to_status="CLOSED", from_status="APPROVED")
    blocked = upload(PNG, "PHOTO", filename="after.png")
    assert (blocked.status_code, blocked.json()["type"]) == (409, "claim_closed")
    assert client.get("/api/v1/claims/clm-1/documents", headers=customer).status_code == 200
    assert client.get(f"/api/v1/documents/{doc['id']}/content", headers=customer).status_code == 200


def test_upload_validation_errors(known_claim, upload, client, customer) -> None:
    known_claim()
    assert upload(JPEG, "PASSPORT", filename="x.jpg").status_code == 422
    missing_file = client.post("/api/v1/claims/clm-1/documents", data={"doc_type": "FIR"}, headers=customer)
    assert missing_file.status_code == 422
