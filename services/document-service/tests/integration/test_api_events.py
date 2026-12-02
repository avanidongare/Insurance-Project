"""Integration tests: consumers and storage compensation (AC-DOC-14, 15)."""

import pytest

from document_service.application.services import UploadCommand
from document_service.domain.errors import ClaimNotFound
from document_service.domain.rules import DocType
from document_service.infrastructure import repositories
from insurance_shared.messaging import EventEnvelope
from insurance_shared.security import Principal, Role

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 200


def test_consumers_are_idempotent(client, upload) -> None:
    """AC-DOC-14."""
    service = client.app.state.document_service
    submitted = EventEnvelope.create(
        "claim.submitted",
        "claim-service",
        {
            "claim_id": "clm-9",
            "claim_number": "CLM-2026-00000009",
            "customer_id": "cust-1",
            "incident_date": "2026-09-12",
            "vehicle_registration": "MH12AB1234",
        },
    )
    assert service.handle_event(submitted) is True
    assert service.handle_event(submitted) is False
    closed = EventEnvelope.create("claim.status_changed", "claim-service", {"claim_id": "clm-9", "to_status": "CLOSED"})
    assert service.handle_event(closed) is True and service.handle_event(closed) is False
    assert upload(JPEG, "PHOTO", claim_id="clm-9", filename="a.jpg").json()["type"] == "claim_closed"

    orphan = EventEnvelope.create("claim.status_changed", "claim-service", {"claim_id": "nope", "to_status": "CLOSED"})
    with pytest.raises(ClaimNotFound):
        service.handle_event(orphan)
    assert service.handle_event(EventEnvelope.create("policy.purchased", "policy-service", {})) is False


def test_commit_failure_removes_file(client, known_claim, doc_root, monkeypatch) -> None:
    """AC-DOC-15 / DOC-BR-15: a failed DB write never leaves an orphan file."""
    known_claim()

    def failing_add(self, document):  # type: ignore[no-untyped-def]
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(repositories.SqlDocumentRepository, "add", failing_add)
    service = client.app.state.document_service
    with pytest.raises(RuntimeError):
        service.upload(Principal("cust-1", Role.CUSTOMER), UploadCommand("clm-1", DocType.PHOTO, "a.jpg", JPEG))
    assert [p for p in doc_root.rglob("*") if p.is_file()] == []
