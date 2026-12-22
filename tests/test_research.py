import json
from contextlib import nullcontext
from io import BytesIO

import pytest
from pydantic import ValidationError

from backend import answers, research
from backend.indexing import extract_claims
from backend.retrieval import Passage, Question


def test_extract_candidates_only_from_evidence():
    paper = {"paper_id": 5, "chunks": [{
        "chunk_id": 20, "chunk_index": 0, "page_number": 1,
        "content": "We conducted interviews with seven learners. The results showed greater engagement.\n"
                   "References\nA study of mobile device usage. We conducted surveys of many students.",
    }]}
    claims = extract_claims(paper, [(4, "A study of mobile device usage")])
    assert [row["name"] for row in claims["methods"]] == ["interview"]
    assert claims["findings"][0]["source"] == 20
    assert claims["citations"] == [{"source": 20, "target": 4}]


@pytest.mark.parametrize("ids,status", [([1], "grounded"), ([999], "unverified"), ([], "insufficient")])
def test_local_answer_selection(monkeypatch, ids, status):
    source = Passage(paper_id=1, title="Study", page_number=3, chunk_index=0, chunk_id=12,
                     content="The participants were interviewed on campus.")
    result = {"choices": [{"message": {"content": json.dumps({"ids": ids})}}]}
    monkeypatch.setattr(answers, "urlopen", lambda *args, **kwargs: BytesIO(json.dumps(result).encode()))
    response = answers.answer_question("Where were participants interviewed?", [source])
    assert response.status == status
    assert response.citations == ([12] if status == "grounded" else [])


def test_question_bounds():
    with pytest.raises(ValidationError):
        Question(question="question", limit=100)
    with pytest.raises(ValidationError):
        Question(question="   ")


def test_index_and_retrieve_isolated(api, isolated_graph, make_pdf, monkeypatch):
    from backend.graph_schema import initialize_schema

    client, _ = api
    driver, database = isolated_graph
    initialize_schema(driver, database)
    response = client.post("/papers/upload", data={"title": "Field study", "year": 2020},
                           files={"file": ("study.pdf", make_pdf("Mobile devices in classrooms.",
                                                                 "Mobile devices support learning."))})
    paper_id = response.json()["id"]
    with driver.session(database=database) as graph, graph.begin_transaction() as tx:
        class TestGraph:
            def execute_write(self, operation, *args):
                return operation(tx, *args)

            def run(self, statement, **parameters):
                if isinstance(statement, str):
                    return tx.run(statement, **parameters)
                return tx.run(
                    "MATCH (c:Chunk {paper_id: $id}) WHERE size(c.embedding) = 384 "
                    "RETURN c.chunk_id AS id, c.embedding_hash AS digest", id=paper_id
                )

        monkeypatch.setattr(research, "graph_session", lambda: nullcontext(TestGraph()))
        assert client.post(f"/papers/{paper_id}/index").json()["embedded"] == 2
        assert client.post(f"/papers/{paper_id}/index").json()["embedded"] == 0
        for mode in ("vector", "hybrid", "graph"):
            result = client.post("/search", json={"question": "mobile devices", "mode": mode})
            assert result.status_code == 200
            assert {item["page_number"] for item in result.json()} == {1, 2}
        assert client.delete(f"/papers/{paper_id}").status_code == 204
        assert client.post("/search", json={"question": "mobile devices"}).json() == []
        tx.rollback()
