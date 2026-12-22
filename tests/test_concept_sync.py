import pytest

from backend.concept_extraction import extract_concepts
from backend.concept_sync import build_mentions, write_mentions
from backend.graph_schema import initialize_schema
from backend.graph_sync import write_paper


def test_concept_sync_reuses_nodes_and_checks_evidence(isolated_graph):
    driver, database = isolated_graph
    initialize_schema(driver, database)
    with driver.session(database=database) as graph, graph.begin_transaction() as transaction:
        for paper_id in (301, 302):
            paper = {
                "paper_id": paper_id, "title": "Study", "year": 2024,
                "chunks": [
                    {"chunk_id": paper_id * 10 + page, "page_number": page,
                     "chunk_index": 0, "content": "Mobile Devices"}
                    for page in (1, 2)
                ],
            }
            write_paper(transaction, paper)
            results = extract_concepts(paper["chunks"])
            mentions = build_mentions(paper, results)
            for _ in range(2):
                assert write_mentions(transaction, paper_id, mentions) == 2
        counts = transaction.run(
            """
            MATCH (p:Paper)-[:HAS_CHUNK]->(c:Chunk)-[r:MENTIONS]->(n:Concept)
            WHERE p.paper_id IN [301, 302] AND n.name = 'mobile devices'
              AND r.status = 'candidate' AND r.extraction_method = 'page-frequency-v1'
            RETURN count(DISTINCT n), count(DISTINCT c), count(r)
            """
        ).values()
        assert counts == [[1, 4, 4]]
        with pytest.raises(RuntimeError, match="stale"):
            write_mentions(transaction, paper_id, [dict(mentions[0], content="changed")])
        transaction.rollback()
