import pytest

from backend.graph_schema import initialize_schema
from backend.graph_sync import PaperNotFound, read_paper, write_paper


def test_sync_preserves_chunks_and_reuses_links(isolated_graph, api, make_pdf):
    client, session_factory = api
    response = client.post(
        "/papers/upload",
        files={"file": ("example.pdf", make_pdf("first", "", "third"))},
        data={"title": "Example", "year": 2024},
    )
    assert response.status_code == 201
    with session_factory() as session:
        paper = read_paper(session, response.json()["id"])
        with pytest.raises(PaperNotFound):
            read_paper(session, 999)

    driver, database = isolated_graph
    initialize_schema(driver, database)
    with driver.session(database=database) as graph, graph.begin_transaction() as transaction:
        assert write_paper(transaction, paper) == 2
        paper["title"] = "Updated"
        assert write_paper(transaction, paper) == 2
        rows = transaction.run(
            """
            MATCH (p:Paper {paper_id: $id})-[:HAS_CHUNK]->(c:Chunk)
            RETURN p.title, c.page_number, c.chunk_index, c.content ORDER BY c.page_number
            """,
            id=paper["paper_id"],
        ).values()
        assert rows == [["Updated", 1, 0, "first"], ["Updated", 3, 0, "third"]]
        transaction.rollback()
