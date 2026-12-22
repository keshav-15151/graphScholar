import pytest

from backend.author_extraction import extract_authors
from backend.author_sync import write_authors
from backend.graph_schema import initialize_schema
from backend.graph_sync import write_paper


def test_author_evidence_and_repeat_sync(isolated_graph):
    driver, database = isolated_graph
    initialize_schema(driver, database)
    content = "Study\nAda Smith and Max Jones\nExample University"
    names = extract_authors("Study", content)
    with driver.session(database=database) as session, session.begin_transaction() as transaction:
        for paper_id in (101, 102):
            chunk_id = paper_id + 1000
            write_paper(transaction, {
                "paper_id": paper_id, "title": "Study", "year": 2024,
                "chunks": [{"chunk_id": chunk_id, "page_number": 1,
                            "chunk_index": 0, "content": content}],
            })
            with pytest.raises(RuntimeError, match="evidence"):
                write_authors(transaction, paper_id, "Study", chunk_id, "stale", names)
            for _ in range(2):
                assert write_authors(transaction, paper_id, "Study", chunk_id, content, names) == 2
        rows = transaction.run(
            """
            MATCH (p:Paper)-[r:AUTHORED_BY]->(a:Author)
            WHERE p.paper_id IN [101, 102]
            RETURN p.paper_id, a.name, r.source_chunk_id, r.position, r.page_number,
                   r.chunk_index, r.status, a.author_id ORDER BY p.paper_id, r.position
            """
        ).values()
        assert len({row[-1] for row in rows}) == 4
        assert [row[:-1] for row in rows] == [
            [paper_id, name, paper_id + 1000, position, 1, 0, "candidate"]
            for paper_id in (101, 102)
            for position, name in enumerate(["Ada Smith", "Max Jones"], start=1)
        ]
        transaction.rollback()
