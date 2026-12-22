import argparse

from neo4j import ManagedTransaction, unit_of_work
from neo4j.exceptions import DriverError, Neo4jError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from backend.graph_database import GraphConfig
from backend.models import Paper


class PaperNotFound(LookupError):
    pass


def read_paper(session: Session, paper_id: int) -> dict:
    statement = select(Paper).options(joinedload(Paper.chunks)).where(Paper.id == paper_id)
    paper = session.scalars(statement).unique().one_or_none()
    if paper is None:
        raise PaperNotFound(f"Paper {paper_id} was not found in PostgreSQL.")
    return {
        "paper_id": paper.id,
        "title": paper.title,
        "year": paper.year,
        "chunks": [
            {
                "chunk_id": chunk.id,
                "content": chunk.content,
                "page_number": chunk.page_number,
                "chunk_index": chunk.chunk_index,
            }
            for chunk in paper.chunks
        ],
    }


@unit_of_work(timeout=30)
def write_paper(transaction: ManagedTransaction, paper: dict) -> int:
    transaction.run(
        """
        MERGE (paper:Paper {paper_id: $paper_id})
        SET paper.title = $title, paper.year = $year
        """,
        paper_id=paper["paper_id"], title=paper["title"], year=paper["year"],
    ).consume()
    chunks = paper["chunks"]
    for start in range(0, len(chunks), 250):
        transaction.run(
            """
            MATCH (paper:Paper {paper_id: $paper_id})
            UNWIND $chunks AS item
            MERGE (chunk:Chunk {chunk_id: item.chunk_id})
            SET chunk.paper_id = $paper_id, chunk.content = item.content,
                chunk.page_number = item.page_number, chunk.chunk_index = item.chunk_index
            MERGE (paper)-[:HAS_CHUNK]->(chunk)
            """,
            paper_id=paper["paper_id"], chunks=chunks[start:start + 250],
        ).consume()
    return len(chunks)


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy one PostgreSQL paper and its chunks to Neo4j.")
    parser.add_argument("--paper-id", required=True, type=int)
    args = parser.parse_args()
    if not 1 <= args.paper_id <= 2147483647:
        parser.error("--paper-id must be a positive PostgreSQL integer")
    try:
        from backend.database import SessionLocal

        with SessionLocal() as session:
            paper = read_paper(session, args.paper_id)
        config = GraphConfig.from_environment()
        with config.open_driver() as driver, driver.session(database=config.database) as graph:
            count = graph.execute_write(write_paper, paper)
    except PaperNotFound as error:
        raise SystemExit(str(error)) from None
    except (SQLAlchemyError, DriverError, Neo4jError, OSError, ValueError, KeyError) as error:
        raise SystemExit(f"Sync failed ({type(error).__name__}). Check both databases and retry.") from None
    print(f"Synced paper {args.paper_id} and {count} chunks to Neo4j.")


if __name__ == "__main__":
    main()
