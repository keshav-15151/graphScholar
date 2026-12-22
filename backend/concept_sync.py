import unicodedata
from typing import TYPE_CHECKING

from neo4j import ManagedTransaction, unit_of_work
from neo4j.exceptions import DriverError, Neo4jError

from backend.graph_database import GraphConfig

if TYPE_CHECKING:
    from backend.concept_extraction import Evidence


@unit_of_work(timeout=30)
def write_mentions(transaction: ManagedTransaction, paper_id: int, mentions: list[dict]) -> int:
    for start in range(0, len(mentions), 250):
        batch = mentions[start:start + 250]
        record = transaction.run(
            """
            UNWIND $batch AS item
            MATCH (:Paper {paper_id: $paper_id})-[:HAS_CHUNK]->(c:Chunk {chunk_id: item.chunk_id})
            WHERE c.paper_id = $paper_id AND c.content = item.content
              AND c.page_number = item.page_number AND c.chunk_index = item.chunk_index
            MERGE (concept:Concept {concept_id: item.concept_id})
            ON CREATE SET concept.name = item.name
            MERGE (c)-[r:MENTIONS {extraction_method: 'page-frequency-v1'}]->(concept)
            ON CREATE SET r.status = 'candidate'
            RETURN count(DISTINCT [c.chunk_id, concept.concept_id]) AS matched
            """,
            paper_id=paper_id, batch=batch,
        ).single(strict=True)
        if record["matched"] != len(batch):
            raise RuntimeError("Missing or stale graph evidence. Run backend.graph_sync and retry.")
    return len(mentions)


def build_mentions(paper: dict, results: list[tuple[str, list["Evidence"]]]) -> list[dict]:
    chunks = {chunk["chunk_id"]: chunk for chunk in paper["chunks"]}
    mentions = {}
    for phrase, sources in results:
        name = unicodedata.normalize("NFC", " ".join(phrase.casefold().split()))
        concept_id = f"phrase:{name}"
        for source in sources:
            chunk = chunks[source.chunk_id]
            mentions[concept_id, source.chunk_id] = {
                "concept_id": concept_id,
                "name": name,
                "chunk_id": source.chunk_id,
                "page_number": source.page_number,
                "chunk_index": source.chunk_index,
                "content": chunk["content"],
            }
    return list(mentions.values())


def sync_concepts(paper: dict, results: list[tuple[str, list["Evidence"]]]) -> int:
    mentions = build_mentions(paper, results)
    try:
        config = GraphConfig.from_environment()
        with config.open_driver() as driver, driver.session(database=config.database) as graph:
            return graph.execute_write(write_mentions, paper["paper_id"], mentions)
    except (Neo4jError, DriverError, OSError, ValueError) as error:
        raise RuntimeError(f"Concept sync failed ({type(error).__name__}). Check Neo4j setup.") from None
