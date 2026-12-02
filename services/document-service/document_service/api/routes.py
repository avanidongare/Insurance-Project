"""HTTP routes — thin adapters over the application service (specs/api-spec.md)."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from document_service import SERVICE_NAME
from document_service.api.schemas import DocumentResponse, HealthResponse, ProblemDetail, VerificationRequest
from document_service.application.services import STAFF, DocumentApplicationService, UploadCommand
from document_service.domain.errors import FileTooLarge
from document_service.domain.rules import EXTENSION_FOR, DocType
from insurance_shared.security.fastapi_auth import require_roles
from insurance_shared.security.principal import Principal, Role

MULTIPART_OVERHEAD_BYTES = 64 * 1024


def _problem(*codes: int) -> dict[int | str, dict]:
    return {code: {"model": ProblemDetail, "content": {"application/problem+json": {}}} for code in codes}


def get_service(request: Request) -> DocumentApplicationService:
    return request.app.state.document_service


Service = Annotated[DocumentApplicationService, Depends(get_service)]
Reader = Annotated[Principal, Depends(require_roles(Role.CUSTOMER, Role.ADJUSTER, Role.ADMIN))]
Staff = Annotated[Principal, Depends(require_roles(Role.ADJUSTER, Role.ADMIN))]

documents = APIRouter(prefix="/api/v1", tags=["documents"])
health = APIRouter(tags=["health"])


def _out(document, principal: Principal) -> DocumentResponse:  # type: ignore[no-untyped-def]
    return DocumentResponse.of(document, staff=principal.role in STAFF)


@documents.post(
    "/claims/{claim_id}/documents",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a claim document (FR-DOC-01, FR-DOC-03)",
    responses=_problem(401, 403, 404, 409, 413, 415, 422),
)
async def upload_document(
    claim_id: str,
    request: Request,
    principal: Reader,
    service: Service,
    response: Response,
    file: Annotated[UploadFile, File(description="PDF, JPEG or PNG")],
    doc_type: Annotated[DocType, Form()],
) -> DocumentResponse:
    limit = service.limits.max_bytes
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit + MULTIPART_OVERHEAD_BYTES:
        raise FileTooLarge(limit)  # reject early, before reading anything (DOC-BR-03)
    data = await file.read(limit + 1)  # hard cap: never read more than one byte past the limit
    document = service.upload(principal, UploadCommand(claim_id, doc_type, file.filename, data))
    response.headers["Location"] = f"/api/v1/documents/{document.id}"
    return _out(document, principal)


@documents.get(
    "/claims/{claim_id}/documents",
    response_model=list[DocumentResponse],
    summary="List a claim's documents (FR-DOC-02)",
    responses=_problem(401, 403, 404),
)
def list_documents(claim_id: str, principal: Reader, service: Service) -> list[DocumentResponse]:
    return [_out(d, principal) for d in service.list_for_claim(principal, claim_id)]


@documents.get(
    "/documents/{document_id}",
    response_model=DocumentResponse,
    summary="Document metadata",
    responses=_problem(401, 403, 404),
)
def get_document(document_id: str, principal: Reader, service: Service) -> DocumentResponse:
    return _out(service.get(principal, document_id), principal)


@documents.get(
    "/documents/{document_id}/content",
    summary="Download a document (FR-DOC-02)",
    response_class=Response,
    responses={
        200: {"content": {"application/pdf": {}, "image/jpeg": {}, "image/png": {}}},
        **_problem(401, 403, 404, 500),
    },
)
def download_document(document_id: str, principal: Reader, service: Service) -> Response:
    document, data = service.download(principal, document_id)
    filename = f"{document.id}.{EXTENSION_FOR[document.content_type]}"  # never the user-supplied name
    return Response(
        content=data,
        media_type=document.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@documents.post(
    "/documents/{document_id}/verification",
    response_model=DocumentResponse,
    summary="Manual verification by an adjuster (DOC-BR-10, BR-13)",
    responses=_problem(401, 403, 404, 422),
)
def verify_document(
    document_id: str, body: VerificationRequest, principal: Staff, service: Service
) -> DocumentResponse:
    return _out(service.verify(principal, document_id, is_valid=body.is_valid, note=body.note), principal)


@health.get("/health", response_model=HealthResponse, summary="Liveness probe")
def liveness() -> HealthResponse:
    return HealthResponse(status="ok", service=SERVICE_NAME)


@health.get(
    "/ready", response_model=HealthResponse, summary="Readiness probe", responses={503: {"model": HealthResponse}}
)
def readiness(request: Request) -> HealthResponse | JSONResponse:
    try:
        with request.app.state.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        ready = request.app.state.storage.is_writable()
    except Exception:  # noqa: BLE001 - any dependency failure means "not ready"
        ready = False
    if not ready:
        return JSONResponse({"status": "unavailable", "service": SERVICE_NAME}, status_code=503)
    return HealthResponse(status="ready", service=SERVICE_NAME)
