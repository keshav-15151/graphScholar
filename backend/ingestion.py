import os
import re
from dataclasses import dataclass
from io import BytesIO
from typing import BinaryIO

from pypdf import PdfReader
from pypdf.errors import DependencyError, PyPdfError


@dataclass(frozen=True)
class IngestionLimits:
    max_upload_bytes: int = 10 * 1024 * 1024
    max_pages: int = 200
    max_text_chars: int = 1_000_000
    chunk_size: int = 1000
    chunk_overlap: int = 150

    def __post_init__(self):
        if min(self.max_upload_bytes, self.max_pages, self.max_text_chars, self.chunk_size) < 1:
            raise ValueError("PDF limits and chunk size must be positive")
        if not 0 <= self.chunk_overlap < self.chunk_size:
            raise ValueError("Chunk overlap must be nonnegative and smaller than chunk size")

    @classmethod
    def from_environment(cls):
        defaults = cls()
        return cls(
            max_upload_bytes=int(os.getenv("PDF_MAX_UPLOAD_BYTES", defaults.max_upload_bytes)),
            max_pages=int(os.getenv("PDF_MAX_PAGES", defaults.max_pages)),
            max_text_chars=int(os.getenv("PDF_MAX_TEXT_CHARS", defaults.max_text_chars)),
            chunk_size=int(os.getenv("PDF_CHUNK_SIZE", defaults.chunk_size)),
            chunk_overlap=int(os.getenv("PDF_CHUNK_OVERLAP", defaults.chunk_overlap)),
        )


@dataclass(frozen=True)
class ExtractedChunk:
    page_number: int
    chunk_index: int
    content: str


@dataclass(frozen=True)
class ExtractedPdf:
    total_pages: int
    chunks: list[ExtractedChunk]


class InvalidPdf(ValueError):
    pass


class PdfLimitExceeded(InvalidPdf):
    pass


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    if not 0 <= overlap < size:
        raise ValueError("Chunk overlap must be nonnegative and smaller than chunk size")

    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # Prefer a word boundary in the last quarter while guaranteeing progress.
            boundary = text.rfind(" ", start + max(overlap + 1, size * 3 // 4), end)
            if boundary != -1:
                end = boundary
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks


def extract_pdf(source: BinaryIO, limits: IngestionLimits) -> ExtractedPdf:
    data = source.read(limits.max_upload_bytes + 1)
    if len(data) > limits.max_upload_bytes:
        raise PdfLimitExceeded(f"PDF exceeds the {limits.max_upload_bytes}-byte upload limit")
    if not data:
        raise InvalidPdf("PDF file is empty")
    if not data.startswith(b"%PDF-"):
        raise InvalidPdf("File does not have a PDF signature")

    pages = []
    text_chars = 0
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise InvalidPdf("Encrypted PDFs are not supported")
        total_pages = len(reader.pages)
        if total_pages > limits.max_pages:
            raise PdfLimitExceeded(f"PDF exceeds the {limits.max_pages}-page limit")
        for page_number, page in enumerate(reader.pages, start=1):
            raw_text = page.extract_text() or ""
            text_chars += len(raw_text)
            if text_chars > limits.max_text_chars:
                raise PdfLimitExceeded(
                    f"PDF exceeds the {limits.max_text_chars}-character extracted text limit"
                )
            # Retain line breaks and printable characters. PostgreSQL text cannot contain NUL.
            text = raw_text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", " ")
            text = re.sub(r"[^\S\n]+", " ", text).strip()
            if text:
                pages.append((page_number, text))
    except InvalidPdf:
        raise
    except (DependencyError, NotImplementedError) as exc:
        raise InvalidPdf("PDF uses an unsupported feature") from exc
    except (PyPdfError, ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError) as exc:
        raise InvalidPdf("PDF is malformed or could not be parsed") from exc

    if not pages:
        raise InvalidPdf("PDF has no extractable text. OCR is not supported yet")

    chunks = [
        ExtractedChunk(page_number, chunk_index, content)
        for page_number, text in pages
        for chunk_index, content in enumerate(chunk_text(text, limits.chunk_size, limits.chunk_overlap))
    ]
    return ExtractedPdf(total_pages, chunks)
