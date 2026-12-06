from dataclasses import replace

import pytest
from sqlalchemy import delete, select

from backend.ingestion import ExtractedChunk, ExtractedPdf
from backend.models import Paper, PaperChunk


def upload(client, pdf, title="Fixture paper", year="2024"):
    return client.post(
        "/papers/upload",
        files={"file": ("fixture.bin", pdf, "application/octet-stream")},
        data={"title": title, "year": year},
    )


def test_upload_preserves_page_provenance_and_creates_new_papers(api, make_pdf):
    client, session_factory = api
    pdf = make_pdf("first page", "", "third page")
    response = upload(client, pdf)
    assert response.status_code == 201
    paper = response.json()
    assert paper == {
        "id": paper["id"], "title": "Fixture paper", "year": 2024,
        "total_pages": 3, "chunk_count": 2,
    }
    duplicate = upload(client, pdf)
    assert duplicate.status_code == 201
    assert duplicate.json()["id"] != paper["id"]
    with session_factory() as session:
        chunks = session.scalars(
            select(PaperChunk).where(PaperChunk.paper_id == paper["id"])
            .order_by(PaperChunk.page_number, PaperChunk.chunk_index)
        ).all()
        assert [(c.page_number, c.chunk_index, c.content) for c in chunks] == [
            (1, 0, "first page"), (3, 0, "third page"),
        ]


@pytest.mark.parametrize("title, year", [
    ("", "2024"), ("  ", "2024"), ("x" * 256, "2024"),
    ("Valid", "0"), ("Valid", "2101"), ("Valid", "unknown"),
])
def test_invalid_metadata(api, make_pdf, title, year):
    client, _ = api
    assert upload(client, make_pdf("text"), title, year).status_code == 422
    assert client.get("/papers").json() == []


@pytest.mark.parametrize("data, message", [
    (b"", "empty"), (b"nonpdf", "signature"), (b"%PDF-1.7\ninvalid", "malformed"),
])
def test_invalid_pdf(api, data, message):
    client, _ = api
    response = upload(client, data)
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert client.get("/papers").json() == []


def test_no_text_and_encrypted_pdf(api, make_pdf):
    client, _ = api
    for pdf, message in [(make_pdf(""), "OCR"), (make_pdf("text", encrypted=True), "Encrypted")]:
        response = upload(client, pdf)
        assert response.status_code == 422
        assert message in response.json()["detail"]
    assert client.get("/papers").json() == []


def test_file_limit_boundary(api, make_pdf, monkeypatch):
    from backend import main

    client, _ = api
    pdf = make_pdf("text")
    monkeypatch.setattr(main, "ingestion_limits", replace(main.ingestion_limits, max_upload_bytes=len(pdf)))
    assert upload(client, pdf + b"x").status_code == 413
    assert client.get("/papers").json() == []
    assert upload(client, pdf).status_code == 201


@pytest.mark.parametrize("limit", ["max_pages", "max_text_chars"])
def test_extraction_limit_returns_413(api, make_pdf, monkeypatch, limit):
    from backend import main

    client, _ = api
    monkeypatch.setattr(main, "ingestion_limits", replace(main.ingestion_limits, **{limit: 1}))
    assert upload(client, make_pdf("first", "second")).status_code == 413
    assert client.get("/papers").json() == []


def test_chunk_insert_failure_rolls_back_paper(api, make_pdf, monkeypatch):
    from backend import main

    client, session_factory = api
    chunk = ExtractedChunk(1, 0, "duplicate position")
    monkeypatch.setattr(main, "extract_pdf", lambda *_: ExtractedPdf(1, [chunk, chunk]))
    response = upload(client, make_pdf("text"))
    assert response.status_code == 500
    with session_factory() as session:
        assert session.scalars(select(Paper)).all() == []
        assert session.scalars(select(PaperChunk)).all() == []
    monkeypatch.undo()
    assert upload(client, make_pdf("retry")).status_code == 201


def test_upload_reports_paper_sequence_collision_without_disclosing_input(api, make_pdf, caplog):
    client, session_factory = api
    with session_factory() as session:
        # An explicit ID leaves the fresh sequence at 1 and reproduces the collision.
        session.add(Paper(id=1, title="Existing", year=2020))
        session.commit()

    pdf = make_pdf("document-marker")
    response = upload(client, pdf, title="title-marker")
    assert response.status_code == 500
    assert response.json() == {"detail": "Could not save the PDF upload"}
    assert "insert paper" in caplog.text
    assert "sqlstate=23505" in caplog.text
    assert "constraint=papers_pkey" in caplog.text
    assert "document-marker" not in caplog.text
    assert "title-marker" not in caplog.text
    with session_factory() as session:
        assert session.scalars(select(Paper.title)).all() == ["Existing"]
        assert session.scalars(select(PaperChunk)).all() == []

    # PostgreSQL consumes the sequence value even when the insert fails.
    retry = upload(client, pdf)
    assert retry.status_code == 201
    assert retry.json()["id"] == 2


def test_existing_crud_and_api_delete_cascade(api, make_pdf):
    client, session_factory = api
    response = client.post("/papers", json={"title": "Manual", "year": 2022})
    assert response.status_code == 201
    manual = response.json()
    assert manual == {"id": manual["id"], "title": "Manual", "year": 2022}
    uploaded = upload(client, make_pdf("text")).json()
    paper_id = uploaded["id"]
    assert client.get("/papers").json() == [
        manual, {"id": paper_id, "title": "Fixture paper", "year": 2024},
    ]
    assert client.get("/papers/year/2022").json() == [manual]
    assert client.get(f"/papers/{manual['id']}").json() == manual
    update = client.put(f"/papers/{manual['id']}", json={"title": "Edited", "year": 2023})
    assert update.json() == {"id": manual["id"], "title": "Edited", "year": 2023}
    response = client.delete(f"/papers/{paper_id}")
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/papers/{paper_id}").status_code == 404
    with session_factory() as session:
        assert session.scalars(select(PaperChunk).where(PaperChunk.paper_id == paper_id)).all() == []


def test_postgresql_foreign_key_cascades_on_direct_delete(api, make_pdf):
    client, session_factory = api
    paper_id = upload(client, make_pdf("text")).json()["id"]
    with session_factory() as session:
        session.execute(delete(Paper).where(Paper.id == paper_id))
        assert session.scalars(select(PaperChunk).where(PaperChunk.paper_id == paper_id)).all() == []
