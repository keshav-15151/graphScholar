import logging
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from backend.answers import Answer, answer_question
from backend.database import get_db
from backend.graph_database import GraphConfig
from backend.graph_sync import PaperNotFound
from backend.indexing import index_paper
from backend.retrieval import Passage, Question, retrieve


router = APIRouter(tags=["Research"])


@contextmanager
def graph_session():
    try:
        config = GraphConfig.from_environment()
        with config.open_driver() as driver, driver.session(database=config.database) as graph:
            yield graph
    except PaperNotFound:
        raise HTTPException(404, "Paper not found") from None
    except Exception as error:
        logging.getLogger(__name__).error("Research operation failed (%s)", type(error).__name__)
        raise HTTPException(503, "Check Neo4j, graph schema and local embedding files.") from None


@router.post("/papers/{paper_id}/index")
def index_document(paper_id: int = Path(ge=1, le=2147483647), db: Session = Depends(get_db)) -> dict:
    with graph_session() as graph:
        return index_paper(db, graph, paper_id)


@router.post("/search")
def search(request: Question, db: Session = Depends(get_db)) -> list[Passage]:
    with graph_session() as graph:
        return retrieve(db, graph, request)


@router.post("/ask")
def ask(request: Question, db: Session = Depends(get_db)) -> Answer:
    passages = search(request, db)
    db.close()
    return answer_question(request.question, passages)
