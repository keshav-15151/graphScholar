import logging
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from backend.database import get_db
from backend.research import router
from backend.ingestion import IngestionLimits, InvalidPdf, PdfLimitExceeded, extract_pdf
from backend.models import Paper, PaperChunk
from backend.schemas import PaperCreate, PaperResponse, PaperUpdate, PaperUploadResponse


app = FastAPI()
app.include_router(router)
ingestion_limits = IngestionLimits.from_environment()
logger = logging.getLogger(__name__)


@app.get("/")
def home():
    return {"message": "GraphScholar is running!"}


@app.get("/papers", response_model=list[PaperResponse])
def get_papers(db: Session = Depends(get_db)):
    statement = select(Paper).order_by(Paper.id)
    return db.scalars(statement).all()


@app.get("/papers/{paper_id}", response_model=PaperResponse)
def get_paper(
    paper_id: int,
    db: Session = Depends(get_db),
):
    paper = db.get(Paper, paper_id)

    if paper is None:
        raise HTTPException(
            status_code=404,
            detail="Paper not found",
        )

    return paper


@app.get("/papers/year/{year}", response_model=list[PaperResponse])
def get_papers_by_year(
    year: int,
    db: Session = Depends(get_db),
):
    statement = (
        select(Paper)
        .where(Paper.year == year)
        .order_by(Paper.id)
    )
    return db.scalars(statement).all()
  
@app.post("/papers", response_model=PaperResponse, status_code=status.HTTP_201_CREATED)
def create_paper(
    paper_data: PaperCreate,
    db: Session = Depends(get_db),
):
    paper = Paper(
        title=paper_data.title,
        year=paper_data.year,
    )

    try:
        db.add(paper)
        db.commit()
        db.refresh(paper)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Could not save the paper",
        )

    return paper


@app.post("/papers/upload", response_model=PaperUploadResponse, status_code=status.HTTP_201_CREATED)
def upload_paper(
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()],
    year: Annotated[int, Form()],
    db: Session = Depends(get_db),
):
    # FastAPI owns the upload lifecycle when validation prevents entry into this route.
    with file.file as source:
        try:
            metadata = PaperCreate(title=title, year=year)
        except ValidationError as exc:
            errors = [
                {**error, "loc": ("body", *error["loc"])}
                for error in exc.errors(include_url=False)
            ]
            raise RequestValidationError(errors) from exc
        if not metadata.title.strip() or "\x00" in metadata.title:
            raise HTTPException(status_code=422, detail="Title must contain text and no NUL characters")
        try:
            pdf = extract_pdf(source, ingestion_limits)
        except PdfLimitExceeded as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        except InvalidPdf as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    paper = Paper(title=metadata.title, year=metadata.year)
    stage = "insert paper"
    try:
        db.add(paper)
        db.flush()
        stage = "commit paper and chunks"
        db.add_all(
            PaperChunk(
                paper_id=paper.id,
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
            )
            for chunk in pdf.chunks
        )
        response = PaperUploadResponse(
            id=paper.id,
            title=paper.title,
            year=paper.year,
            total_pages=pdf.total_pages,
            chunk_count=len(pdf.chunks),
        )
        db.commit()
    except SQLAlchemyError as exc:
        original = exc.orig if isinstance(exc, DBAPIError) else None
        sqlstate = getattr(original, "sqlstate", None)
        constraint = getattr(getattr(original, "diag", None), "constraint_name", None)
        if constraint not in {"papers_pkey", "paper_chunks_pkey", "uq_paper_page_chunk"}:
            constraint = None
        # SQLAlchemy exception strings and tracebacks can include SQL parameters and PDF text.
        logger.error(
            "PDF upload persistence failed during %s (exception=%s, sqlstate=%s, constraint=%s)",
            stage,
            type(exc).__name__,
            sqlstate,
            constraint,
        )
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not save the PDF upload") from exc
    return response


@app.put("/papers/{paper_id}", response_model=PaperResponse)
def update_paper(
    paper_id: int,
    paper_data: PaperUpdate,
    db: Session = Depends(get_db),
):
    paper = db.get(Paper, paper_id)

    if paper is None:
        raise HTTPException(
            status_code=404,
            detail="Paper not found",
        )

    paper.title = paper_data.title
    paper.year = paper_data.year

    try:
        db.commit()
        db.refresh(paper)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Could not update the paper",
        )

    return paper


@app.delete("/papers/{paper_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_paper(
    paper_id: int,
    db: Session = Depends(get_db),
):
    paper = db.get(Paper, paper_id)

    if paper is None:
        raise HTTPException(
            status_code=404,
            detail="Paper not found",
        )

    try:
        db.delete(paper)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Could not delete the paper",
        )
