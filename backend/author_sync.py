import unicodedata

from neo4j import ManagedTransaction, unit_of_work
from neo4j.exceptions import DriverError, Neo4jError

from backend.graph_database import GraphConfig


@unit_of_work(timeout=15)
def write_authors(
    transaction: ManagedTransaction,
    paper_id: int,
    title: str,
    chunk_id: int,
    content: str,
    names: list[str],
) -> int:
    authors = {}
    for position, name in enumerate(names, start=1):
        normalized = " ".join(unicodedata.normalize("NFC", name).casefold().split())
        author_id = f"byline:{paper_id}:{normalized}"
        authors.setdefault(author_id, {"id": author_id, "name": name, "position": position})
    if not authors:
        return 0
    result = transaction.run(
        """
        MATCH (p:Paper {paper_id: $paper_id, title: $title})-[:HAS_CHUNK]->
              (c:Chunk {chunk_id: $chunk_id, paper_id: $paper_id, page_number: 1, chunk_index: 0})
        WHERE c.content = $content
        WITH DISTINCT p, c
        UNWIND $authors AS item
        MERGE (a:Author {author_id: item.id})
        SET a.name = item.name
        MERGE (p)-[r:AUTHORED_BY]->(a)
        SET r.source_chunk_id = c.chunk_id, r.page_number = c.page_number,
            r.chunk_index = c.chunk_index, r.position = item.position,
            r.extraction_method = 'byline-v1', r.status = 'candidate'
        RETURN count(r) AS total
        """,
        paper_id=paper_id, title=title, chunk_id=chunk_id, content=content,
        authors=list(authors.values()),
    ).single(strict=True)
    if result["total"] != len(authors):
        raise RuntimeError("Graph evidence is missing or inconsistent. Run backend.graph_sync first.")
    return result["total"]


def sync_authors(paper_id: int, title: str, chunk_id: int, content: str, names: list[str]) -> int:
    try:
        config = GraphConfig.from_environment()
        with config.open_driver() as driver, driver.session(database=config.database) as graph:
            return graph.execute_write(write_authors, paper_id, title, chunk_id, content, names)
    except (Neo4jError, DriverError, OSError, ValueError) as error:
        raise RuntimeError(f"Author sync failed ({type(error).__name__}). Check Neo4j setup.") from None
