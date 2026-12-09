"""LangGraph document text extraction: PDF or JPEG/PNG OCR."""

import io
import logging
from typing import Literal, TypedDict

from langgraph.graph import END, StateGraph

logger = logging.getLogger(__name__)
MAX_PAGES = 10
OCR_TIMEOUT_SECONDS = 20


class ExtractionState(TypedDict, total=False):
    content_type: str
    data: bytes
    source_type: Literal["pdf", "image", "unsupported"]
    text: str


class PypdfTextExtractor:
    """OCR/Document Extraction Agent implemented as a LangGraph workflow."""

    def __init__(self) -> None:
        graph = StateGraph(ExtractionState)
        graph.add_node("detect_source", self._detect_source)
        graph.add_node("extract_pdf", self._extract_pdf)
        graph.add_node("extract_image", self._extract_image)
        graph.add_node("normalize", self._normalize)
        graph.set_entry_point("detect_source")
        graph.add_conditional_edges("detect_source", self._source_route, ["extract_pdf", "extract_image", "normalize"])
        graph.add_edge("extract_pdf", "normalize")
        graph.add_edge("extract_image", "normalize")
        graph.add_edge("normalize", END)
        self._graph = graph.compile()

    def extract(self, content_type: str, data: bytes) -> str:
        result = self._graph.invoke({"content_type": content_type, "data": data})
        return str(result.get("text", "")).strip()

    @staticmethod
    def _detect_source(state: ExtractionState) -> dict:
        content_type = state.get("content_type", "")
        if content_type == "application/pdf":
            return {"source_type": "pdf"}
        if content_type in {"image/jpeg", "image/png"}:
            return {"source_type": "image"}
        return {"source_type": "unsupported"}

    @staticmethod
    def _source_route(state: ExtractionState) -> str:
        return {
            "pdf": "extract_pdf",
            "image": "extract_image",
            "unsupported": "normalize",
        }[state.get("source_type", "unsupported")]

    @staticmethod
    def _extract_pdf(state: ExtractionState) -> dict:
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(state["data"]))
            if reader.is_encrypted:
                return {"text": ""}
            text = "\n".join((page.extract_text() or "") for page in reader.pages[:MAX_PAGES])
            return {"text": text}
        except Exception:
            logger.info("pdf text extraction failed", exc_info=True)
            return {"text": ""}

    @staticmethod
    def _extract_image(state: ExtractionState) -> dict:
        try:
            import pytesseract
            from PIL import Image, ImageOps

            with Image.open(io.BytesIO(state["data"])) as image:
                if image.format not in {"JPEG", "PNG"}:
                    return {"text": ""}
                processed = ImageOps.grayscale(image)
                processed = ImageOps.autocontrast(processed)
                if max(processed.size) < 200:
                    processed = processed.resize((processed.width * 2, processed.height * 2))
                text = pytesseract.image_to_string(processed, timeout=OCR_TIMEOUT_SECONDS)
                return {"text": text}
        except Exception:
            logger.warning("image OCR failed", exc_info=True)
            return {"text": ""}

    @staticmethod
    def _normalize(state: ExtractionState) -> dict:
        # Collapse whitespace within each line but keep line breaks: the validator reads "Field: value" lines.
        lines = (" ".join(line.split()) for line in str(state.get("text", "")).splitlines())
        return {"text": "\n".join(line for line in lines if line)}
