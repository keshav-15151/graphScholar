from io import BytesIO

import pytest

from backend.ingestion import IngestionLimits, InvalidPdf, PdfLimitExceeded, chunk_text, extract_pdf


def test_chunking_uses_word_boundaries_and_exact_overlap():
    text = "alpha bravo charlie delta echo"
    chunks = chunk_text(text, size=14, overlap=3)
    assert chunks == ["alpha bravo", "avo charlie", "lie delta echo"]
    assert [chunk[-3:] for chunk in chunks[:-1]] == [chunk[:3] for chunk in chunks[1:]]


def test_chunking_handles_unbroken_text_and_zero_overlap():
    assert chunk_text("abcdefgh", 4, 2) == ["abcd", "cdef", "efgh"]
    assert chunk_text("abcd", 2, 0) == ["ab", "cd"]
    assert chunk_text("", 4, 0) == []


@pytest.mark.parametrize("overlap", [-1, 4, 5])
def test_invalid_overlap(overlap):
    with pytest.raises(ValueError, match="overlap"):
        IngestionLimits(chunk_size=4, chunk_overlap=overlap)
    with pytest.raises(ValueError, match="overlap"):
        chunk_text("abc", 4, overlap)


def test_environment_configuration(monkeypatch):
    monkeypatch.setenv("PDF_MAX_UPLOAD_BYTES", "1234")
    monkeypatch.setenv("PDF_MAX_PAGES", "3")
    monkeypatch.setenv("PDF_MAX_TEXT_CHARS", "100")
    monkeypatch.setenv("PDF_CHUNK_SIZE", "20")
    monkeypatch.setenv("PDF_CHUNK_OVERLAP", "2")
    assert IngestionLimits.from_environment() == IngestionLimits(1234, 3, 100, 20, 2)


def test_extraction_preserves_original_pages_and_resets_chunk_index(make_pdf):
    pdf = extract_pdf(BytesIO(make_pdf("one   two three", "", "four")), IngestionLimits(
        chunk_size=8, chunk_overlap=2,
    ))
    assert pdf.total_pages == 3
    assert [(c.page_number, c.chunk_index, c.content) for c in pdf.chunks] == [
        (1, 0, "one two"), (1, 1, "wo three"), (3, 0, "four"),
    ]


@pytest.mark.parametrize("data, message", [
    (b"", "empty"),
    (b"plain text", "signature"),
    (b"%PDF-1.7\ninvalid", "malformed"),
])
def test_rejects_invalid_files(data, message):
    with pytest.raises(InvalidPdf, match=message):
        extract_pdf(BytesIO(data), IngestionLimits())


def test_extraction_rejects_encrypted_and_blank_documents(make_pdf):
    with pytest.raises(InvalidPdf, match="Encrypted"):
        extract_pdf(BytesIO(make_pdf("text", encrypted=True)), IngestionLimits())
    with pytest.raises(InvalidPdf, match="OCR"):
        extract_pdf(BytesIO(make_pdf("", "   ")), IngestionLimits())


@pytest.mark.parametrize("limits, message", [
    (IngestionLimits(max_upload_bytes=10), "upload"),
    (IngestionLimits(max_pages=1), "page"),
    (IngestionLimits(max_text_chars=5), "extracted text"),
])
def test_extraction_limits(make_pdf, limits, message):
    with pytest.raises(PdfLimitExceeded, match=message):
        extract_pdf(BytesIO(make_pdf("abcdef", "ghijk")), limits)
