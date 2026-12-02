"""Unit tests for upload rules (test-scenarios #1, #2)."""

import pytest

from document_service.domain.rules import sanitize_filename, sniff_content_type


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"%PDF-1.7\n...", "application/pdf"),
        (b"\xff\xd8\xff\xe0JFIF", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\nIHDR", "image/png"),
        (b"GIF89a....", None),
        (b"MZ\x90\x00 windows executable", None),
        (b"%PD", None),  # truncated signature
        (b"hello world", None),
        (b"", None),
        (b" %PDF-1.4", None),  # signature must be at offset 0
    ],
)
def test_sniff_content_type(data: bytes, expected: str | None) -> None:
    """DOC-BR-04: real type from magic bytes only."""
    assert sniff_content_type(data) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("fir.pdf", "fir.pdf"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Windows\\system32\\evil.pdf", "evil.pdf"),
        ("rep\x00ort\r\n.pdf", "report.pdf"),
        ("invoice\u202egpj.pdf", "invoicegpj.pdf"),  # right-to-left override (format char) removed
        ("   ", "document"),
        ("..", "document"),
        (None, "document"),
        ("a" * 300 + ".pdf", "a" * 255),
    ],
)
def test_sanitize_filename(raw: str | None, expected: str) -> None:
    """DOC-BR-05: display name only, never a path."""
    assert sanitize_filename(raw) == expected
