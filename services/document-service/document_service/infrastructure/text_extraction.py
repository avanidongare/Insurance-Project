"""Text extraction for validation. PDFs via pypdf (BSD); images have no OCR in v1 (DOC-BR-09)."""

import io
import logging

logger = logging.getLogger(__name__)
MAX_PAGES = 10


class PypdfTextExtractor:
    def extract(self, content_type: str, data: bytes) -> str:
        if content_type != "application/pdf":
            return ""  # roadmap: OCR / Claude vision for images
        from pypdf import PdfReader  # local import keeps module import cheap

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                return ""
            return "\n".join((page.extract_text() or "") for page in reader.pages[:MAX_PAGES])
        except Exception:
            logger.info("pdf text extraction failed", exc_info=True)
            return ""
