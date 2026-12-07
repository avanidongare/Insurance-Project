"""Use cases for document-service."""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from document_service import SERVICE_NAME
from document_service.application.ports import Clock, DocumentStorage, DocumentValidator, TextExtractor, UnitOfWork
from document_service.domain.entities import ClaimProjection, Document, new_id
from document_service.domain.errors import (
    ClaimClosed,
    ClaimNotFound,
    DocumentAlreadyUploaded,
    DocumentIntegrityError,
    DocumentLimitReached,
    DocumentNotFound,
    EmptyFile,
    FileTooLarge,
    MedicalDocumentsNotApplicable,
    UnsupportedMediaType,
)
from document_service.domain.rules import (
    EXTENSION_FOR,
    MEDICAL_DOC_TYPES,
    DocType,
    ValidationStatus,
    sanitize_filename,
    sniff_content_type,
)
from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.security.principal import Principal, Role

logger = logging.getLogger(__name__)
STAFF = (Role.ADJUSTER, Role.ADMIN)


@dataclass(frozen=True, slots=True)
class UploadLimits:
    max_bytes: int = 10 * 1024 * 1024
    max_documents_per_claim: int = 20


@dataclass(frozen=True, slots=True)
class UploadCommand:
    claim_id: str
    doc_type: DocType
    filename: str | None
    data: bytes  # read by the API with a hard cap of max_bytes + 1


class DocumentApplicationService:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        storage: DocumentStorage,
        extractor: TextExtractor,
        validator: DocumentValidator | None,
        clock: Clock,
        limits: UploadLimits | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._storage = storage
        self._extractor = extractor
        self._validator = validator
        self._clock = clock
        self.limits = limits or UploadLimits()
        self._handlers = {"claim.submitted": self._on_claim_submitted, "claim.status_changed": self._on_status_changed}

    @property
    def consumed_event_types(self) -> list[str]:
        return sorted(self._handlers)

    # ------------------------------------------------------------------ upload
    def upload(self, principal: Principal, cmd: UploadCommand) -> Document:
        """FR-DOC-01/03. DOC-BR-01..09, 13, 15."""
        now = self._clock()
        with self._uow_factory() as uow:
            claim = self._claim_for(uow, principal, cmd.claim_id)
            if claim.is_closed:
                raise ClaimClosed()
            if cmd.doc_type in MEDICAL_DOC_TYPES and not claim.injury_involved:
                raise MedicalDocumentsNotApplicable()  # DOC-BR-16: health data only where it is needed
            if not cmd.data:
                raise EmptyFile()
            if len(cmd.data) > self.limits.max_bytes:
                raise FileTooLarge(self.limits.max_bytes)
            content_type = sniff_content_type(cmd.data)
            if content_type is None:
                raise UnsupportedMediaType()
            sha256 = hashlib.sha256(cmd.data).hexdigest()
            if uow.documents.exists_on_claim(claim.claim_id, sha256):
                raise DocumentAlreadyUploaded()
            if uow.documents.count_for_claim(claim.claim_id) >= self.limits.max_documents_per_claim:
                raise DocumentLimitReached(self.limits.max_documents_per_claim)

            document_id = new_id()
            document = Document(
                id=document_id,
                claim_id=claim.claim_id,
                customer_id=claim.customer_id,
                uploaded_by=principal.subject,
                doc_type=cmd.doc_type,
                original_filename=sanitize_filename(cmd.filename),
                content_type=content_type,
                size_bytes=len(cmd.data),
                sha256=sha256,
                storage_key=f"{claim.claim_id}/{document_id}.{EXTENSION_FOR[content_type]}",
                duplicate_document=uow.documents.exists_on_other_claim(claim.claim_id, sha256),
                created_at=now,
                updated_at=now,
            )
            self._validate(document, cmd.data, claim, now)

            self._storage.save(document.storage_key, cmd.data)
            try:
                uow.documents.add(document)
                uow.add_event(self._uploaded_event(document, now))
                if document.publishes_validation:
                    uow.add_event(self._validated_event(document, now))
                uow.commit()
            except BaseException:
                self._storage.delete(document.storage_key)  # DOC-BR-15 compensation
                raise
        logger.info(
            "document uploaded",
            extra={
                "event": "document.uploaded",
                "document_id": document.id,
                "claim_id": document.claim_id,
                "doc_type": document.doc_type.value,
                "validation_status": document.validation_status.value,
                "duplicate_document": document.duplicate_document,
            },
        )
        return document

    def _validate(self, document: Document, data: bytes, claim: ClaimProjection, now: datetime) -> None:
        """DOC-BR-09: AI validation is advisory — failures leave the document PENDING."""
        if document.doc_type is DocType.OTHER:
            document.validation_status = ValidationStatus.NOT_REQUIRED
            return
        if self._validator is None:
            return
        try:
            text = self._extractor.extract(document.content_type, data)
            outcome = self._validator.validate(
                doc_type=document.doc_type.value,
                filename=document.original_filename,
                content_type=document.content_type,
                size_bytes=document.size_bytes,
                text=text,
                incident_date=claim.incident_date,
                vehicle_registration=claim.vehicle_registration,
                document_id=document.id,
            )
        except Exception:
            logger.warning("document validation failed; left PENDING", exc_info=True)
            return
        document.apply_ai_outcome(outcome, now)

    # ------------------------------------------------------------------ reads
    def list_for_claim(self, principal: Principal, claim_id: str) -> list[Document]:
        with self._uow_factory() as uow:
            self._claim_for(uow, principal, claim_id)
            return uow.documents.list_for_claim(claim_id)

    def get(self, principal: Principal, document_id: str) -> Document:
        with self._uow_factory() as uow:
            return self._document_for(uow, principal, document_id)

    def download(self, principal: Principal, document_id: str) -> tuple[Document, bytes]:
        """DOC-BR-11: integrity re-checked before serving."""
        with self._uow_factory() as uow:
            document = self._document_for(uow, principal, document_id)
        data = self._storage.read(document.storage_key)
        if hashlib.sha256(data).hexdigest() != document.sha256:
            logger.error("document integrity check failed", extra={"document_id": document.id})
            raise DocumentIntegrityError()
        return document, data

    # ------------------------------------------------------------------ manual verification
    def verify(self, principal: Principal, document_id: str, *, is_valid: bool, note: str) -> Document:
        """DOC-BR-10 (ADJUSTER/ADMIN, enforced at the API and re-checked here)."""
        if principal.role not in STAFF:
            raise DocumentNotFound()
        now = self._clock()
        with self._uow_factory() as uow:
            document = self._document_for(uow, principal, document_id)
            document.verify_manually(is_valid, note, principal.subject, now)
            uow.documents.save(document)
            uow.add_event(self._validated_event(document, now))
            uow.commit()
        logger.info(
            "document verified manually",
            extra={"document_id": document.id, "is_valid": is_valid, "actor_id": principal.subject},
        )
        return document

    # ------------------------------------------------------------------ consumed events
    def handle_event(self, event: EventEnvelope) -> bool:
        """DOC-BR-14: idempotent. Returns False for duplicates/unexpected types; raises for unknown claims."""
        handler = self._handlers.get(event.event_type)
        if handler is None:
            return False
        now = self._clock()
        with self._uow_factory() as uow:
            if uow.processed_events.exists(event.event_id):
                return False
            handler(event, now, uow)
            uow.processed_events.add(event.event_id, event.event_type, now)
            uow.commit()
        return True

    @staticmethod
    def _on_claim_submitted(event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        d = event.data
        if uow.claims.get(d["claim_id"]) is None:
            uow.claims.upsert(
                ClaimProjection(
                    claim_id=d["claim_id"],
                    claim_number=d["claim_number"],
                    customer_id=d["customer_id"],
                    incident_date=date.fromisoformat(d["incident_date"]),
                    vehicle_registration=d.get("vehicle_registration"),
                    status="SUBMITTED",
                    updated_at=now,
                    injury_involved=bool(d.get("injury_involved", False)),
                )
            )

    @staticmethod
    def _on_status_changed(event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        claim = uow.claims.get(event.data["claim_id"])
        if claim is None:
            raise ClaimNotFound()  # out of order: retried until claim.submitted has been processed
        claim.status = event.data["to_status"]
        claim.updated_at = now
        uow.claims.upsert(claim)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _claim_for(uow: UnitOfWork, principal: Principal, claim_id: str) -> ClaimProjection:
        claim = uow.claims.get(claim_id)
        if claim is None:
            raise ClaimNotFound()
        if principal.role in STAFF or (principal.role is Role.CUSTOMER and claim.customer_id == principal.subject):
            return claim
        raise ClaimNotFound()  # IDOR -> 404

    @staticmethod
    def _document_for(uow: UnitOfWork, principal: Principal, document_id: str) -> Document:
        document = uow.documents.get(document_id)
        if document is None:
            raise DocumentNotFound()
        if principal.role in STAFF or (principal.role is Role.CUSTOMER and document.customer_id == principal.subject):
            return document
        raise DocumentNotFound()

    @staticmethod
    def _uploaded_event(d: Document, now: datetime) -> EventEnvelope:
        return EventEnvelope.create(
            "document.uploaded",
            SERVICE_NAME,
            {
                "document_id": d.id,
                "claim_id": d.claim_id,
                "customer_id": d.customer_id,
                "doc_type": d.doc_type.value,
                "sha256": d.sha256,
                "duplicate_document": d.duplicate_document,
            },
            occurred_at=now,
        )

    @staticmethod
    def _validated_event(d: Document, now: datetime) -> EventEnvelope:
        return EventEnvelope.create(
            "document.validated",
            SERVICE_NAME,
            {
                "document_id": d.id,
                "claim_id": d.claim_id,
                "doc_type": d.doc_type.value,
                "is_valid": d.validation_status is ValidationStatus.VALID,
                "issues": d.current_issue_codes,
                "validated_by": d.validated_by,
            },
            occurred_at=now,
        )
