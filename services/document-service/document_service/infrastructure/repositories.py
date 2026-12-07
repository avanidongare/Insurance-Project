"""SQLAlchemy repositories and unit of work."""

import json
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from document_service.domain.entities import ClaimProjection, Document, Issue
from document_service.domain.errors import DocumentAlreadyUploaded
from document_service.domain.rules import DocType, ValidationStatus
from document_service.infrastructure.orm import ClaimProjectionRow, DocumentRow, OutboxEventRow, ProcessedEventRow
from insurance_shared.uow import SqlUnitOfWorkBase

_SCALARS = (
    "claim_id", "customer_id", "uploaded_by", "original_filename", "content_type", "size_bytes", "sha256",
    "storage_key", "duplicate_document", "detected_type", "validated_by", "validated_at", "version", "created_at",
    "updated_at",
)  # fmt: skip


def _to_document(row: DocumentRow) -> Document:
    return Document(
        id=row.id,
        doc_type=DocType(row.doc_type),
        validation_status=ValidationStatus(row.validation_status),
        issues=[Issue(**i) for i in json.loads(row.issues)],
        extracted_fields=json.loads(row.extracted_fields),
        notes=json.loads(row.notes),
        **{name: getattr(row, name) for name in _SCALARS},
    )


def _values(d: Document) -> dict:
    return {name: getattr(d, name) for name in _SCALARS} | {
        "doc_type": d.doc_type.value,
        "validation_status": d.validation_status.value,
        "issues": json.dumps([{"code": i.code, "message": i.message, "field": i.field} for i in d.issues]),
        "extracted_fields": json.dumps(d.extracted_fields),
        "notes": json.dumps(d.notes),
    }


class SqlDocumentRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, document_id: str) -> Document | None:
        row = self._s.get(DocumentRow, document_id)
        return _to_document(row) if row else None

    def add(self, document: Document) -> None:
        self._s.add(DocumentRow(id=document.id, **_values(document)))

    def save(self, document: Document) -> None:
        row = self._s.get(DocumentRow, document.id)
        assert row is not None
        for key, value in _values(document).items():
            setattr(row, key, value)

    def list_for_claim(self, claim_id: str) -> list[Document]:
        rows = self._s.scalars(
            select(DocumentRow).where(DocumentRow.claim_id == claim_id).order_by(DocumentRow.created_at, DocumentRow.id)
        )
        return [_to_document(r) for r in rows]

    def count_for_claim(self, claim_id: str) -> int:
        return (
            self._s.scalar(select(func.count()).select_from(DocumentRow).where(DocumentRow.claim_id == claim_id)) or 0
        )

    def exists_on_claim(self, claim_id: str, sha256: str) -> bool:
        query = select(DocumentRow.id).where(DocumentRow.claim_id == claim_id, DocumentRow.sha256 == sha256)
        return self._s.scalar(query.limit(1)) is not None

    def exists_on_other_claim(self, claim_id: str, sha256: str) -> bool:
        query = select(DocumentRow.id).where(DocumentRow.claim_id != claim_id, DocumentRow.sha256 == sha256)
        return self._s.scalar(query.limit(1)) is not None


class SqlClaimProjectionRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, claim_id: str) -> ClaimProjection | None:
        row = self._s.get(ClaimProjectionRow, claim_id)
        if row is None:
            return None
        return ClaimProjection(
            row.claim_id,
            row.claim_number,
            row.customer_id,
            row.incident_date,
            row.vehicle_registration,
            row.status,
            row.updated_at,
            injury_involved=bool(row.injury_involved),
        )

    def upsert(self, claim: ClaimProjection) -> None:
        self._s.merge(
            ClaimProjectionRow(
                claim_id=claim.claim_id,
                claim_number=claim.claim_number,
                customer_id=claim.customer_id,
                incident_date=claim.incident_date,
                vehicle_registration=claim.vehicle_registration,
                status=claim.status,
                updated_at=claim.updated_at,
                injury_involved=claim.injury_involved,
            )
        )


class SqlProcessedEventRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def exists(self, event_id: str) -> bool:
        return self._s.get(ProcessedEventRow, event_id) is not None

    def add(self, event_id: str, event_type: str, at: datetime) -> None:
        self._s.add(ProcessedEventRow(event_id=event_id, event_type=event_type, processed_at=at))


class SqlUnitOfWork(SqlUnitOfWorkBase):
    outbox_model = OutboxEventRow

    def _bind(self, session: Session) -> None:
        self.documents = SqlDocumentRepository(session)
        self.claims = SqlClaimProjectionRepository(session)
        self.processed_events = SqlProcessedEventRepository(session)

    def _translate_integrity_error(self, exc: IntegrityError) -> Exception | None:
        if "documents.claim_id, documents.sha256" in str(exc.orig) or "ux_documents_claim_sha256" in str(exc.orig):
            return DocumentAlreadyUploaded()  # concurrent upload of the same file
        return None
