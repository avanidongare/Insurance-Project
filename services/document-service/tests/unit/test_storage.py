"""Unit tests for local storage and PDF text extraction (test-scenarios #3, #4)."""

from pathlib import Path

import pytest

from document_service.infrastructure.storage import LocalFileStorage, UnsafeStorageKey
from document_service.infrastructure.text_extraction import PypdfTextExtractor


def test_round_trip_and_delete(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "docs")
    storage.save("clm-1/doc-1.pdf", b"%PDF-data")
    assert (tmp_path / "docs" / "clm-1" / "doc-1.pdf").read_bytes() == b"%PDF-data"
    assert storage.read("clm-1/doc-1.pdf") == b"%PDF-data"
    assert not [p for p in (tmp_path / "docs" / "clm-1").iterdir() if p.name.startswith(".upload-")]
    storage.delete("clm-1/doc-1.pdf")
    storage.delete("clm-1/doc-1.pdf")  # idempotent
    assert not (tmp_path / "docs" / "clm-1" / "doc-1.pdf").exists()
    assert storage.is_writable()


@pytest.mark.parametrize(
    "key",
    ["../outside.pdf", "clm-1/../../x.pdf", "/etc/passwd", "clm-1/doc.exe", "clm-1\\doc.pdf", "clm-1/sub/doc.pdf", ""],
)
def test_rejects_unsafe_keys(tmp_path: Path, key: str) -> None:
    """DOC-BR-05: keys are re-validated even though they are server-generated."""
    storage = LocalFileStorage(tmp_path)
    with pytest.raises(UnsafeStorageKey):
        storage.save(key, b"x")


def test_pdf_text_extraction(pdf) -> None:  # type: ignore[no-untyped-def]
    extractor = PypdfTextExtractor()
    text = extractor.extract("application/pdf", pdf(["FIR No: MH/1", "Police Station: Saket (South)"]))
    assert "FIR No: MH/1" in text and "Saket (South)" in text
    assert extractor.extract("application/pdf", b"%PDF-1.4 garbage that is not a pdf") == ""
    assert extractor.extract("image/png", b"\x89PNG\r\n\x1a\n") == ""


def test_image_ocr_extraction() -> None:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (800, 200), "white")
    ImageDraw.Draw(image).text((20, 70), "FIR No: MH-2026-42", fill="black")
    import io

    output = io.BytesIO()
    image.save(output, format="JPEG")

    text = PypdfTextExtractor().extract("image/jpeg", output.getvalue())
    assert "FIR" in text and "MH-2026-42" in text
