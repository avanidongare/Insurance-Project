"""Fixtures for document-service tests: temp DB + temp DOCUMENT_ROOT, in-memory bus, real PDFs, minted JWTs."""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from document_service.config import DocumentSettings
from document_service.main import create_app
from insurance_shared.messaging import EventEnvelope, InMemoryEventBus
from insurance_shared.security import Role, TokenService, TokenSettings

MAX_BYTES = 64 * 1024  # small limit keeps boundary tests fast
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


def make_pdf(lines: list[str]) -> bytes:
    """Minimal valid single-page PDF with Helvetica text (pypdf extracts it line by line)."""

    def esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", r"\(").replace(")", r"\)")

    ops = ["BT /F1 11 Tf 14 TL 72 760 Td", *[f"({esc(line)}) Tj T*" for line in lines], "ET"]
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def fir_pdf(fir_number: str | None = "MH/AND/2026/1182", fir_date: str = "2026-09-13") -> bytes:
    lines = ["FIRST INFORMATION REPORT", "Police Station: Andheri East"]
    if fir_number:
        lines.append(f"FIR No: {fir_number}")
    lines += [f"Date: {fir_date}", "Vehicle reported stolen."]
    return make_pdf(lines)


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 9, 20, 6, 0, tzinfo=UTC))


@pytest.fixture
def settings(tmp_path: Path) -> DocumentSettings:
    return DocumentSettings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'document.db').as_posix()}",
        document_root=str(tmp_path / "documents"),
        max_upload_bytes=MAX_BYTES,
        max_documents_per_claim=5,
        log_level="INFO",
    )


@pytest.fixture
def client(settings: DocumentSettings, clock: FrozenClock) -> Iterator[TestClient]:
    with TestClient(create_app(settings, clock=clock)) as test_client:
        yield test_client


@pytest.fixture
def bus(client: TestClient) -> InMemoryEventBus:
    return client.app.state.publisher


@pytest.fixture
def doc_root(settings: DocumentSettings) -> Path:
    return Path(settings.document_root)


@pytest.fixture
def token(settings: DocumentSettings) -> Callable[..., dict[str, str]]:
    service = TokenService(TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience))

    def _token(role: Role = Role.CUSTOMER, subject: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {service.issue(subject or str(uuid.uuid4()), role).access_token}"}

    return _token


@pytest.fixture
def customer(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.CUSTOMER, "cust-1")


@pytest.fixture
def adjuster(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.ADJUSTER, "adj-1")


@pytest.fixture
def deliver(client: TestClient) -> Callable[..., bool]:
    def _deliver(event_type: str, **data: object) -> bool:
        return client.app.state.document_service.handle_event(EventEnvelope.create(event_type, "claim-service", data))

    return _deliver


@pytest.fixture
def known_claim(deliver) -> Callable[..., str]:  # type: ignore[no-untyped-def]
    """Make a claim known to document-service the way production does: via claim.submitted."""

    def _claim(
        claim_id: str = "clm-1",
        customer_id: str = "cust-1",
        incident_date: str = "2026-09-12",
        vehicle_registration: str | None = "MH12AB1234",
        injury_involved: bool | None = None,  # None: field absent, as in events from claim-service < v1.7
    ) -> str:
        extra = {} if injury_involved is None else {"injury_involved": injury_involved}
        deliver(
            "claim.submitted",
            claim_id=claim_id,
            claim_number=f"CLM-2026-{claim_id[-4:].upper():0>8}",
            customer_id=customer_id,
            incident_date=incident_date,
            vehicle_registration=vehicle_registration,
            **extra,
        )
        return claim_id

    return _claim


@pytest.fixture
def upload(client: TestClient, customer: dict[str, str]) -> Callable[..., object]:
    def _upload(
        content: bytes,
        doc_type: str = "FIR",
        *,
        claim_id: str = "clm-1",
        filename: str = "fir.pdf",
        client_type: str = "application/pdf",
        headers: dict[str, str] | None = None,
    ):  # type: ignore[no-untyped-def]
        return client.post(
            f"/api/v1/claims/{claim_id}/documents",
            files={"file": (filename, content, client_type)},
            data={"doc_type": doc_type},
            headers=headers or customer,
        )

    return _upload


@pytest.fixture
def pdf() -> Callable[[list[str]], bytes]:
    return make_pdf


@pytest.fixture
def fir() -> Callable[..., bytes]:
    return fir_pdf
