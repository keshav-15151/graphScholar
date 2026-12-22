import hashlib
import re
from collections import defaultdict
from typing import Literal

from neo4j import Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.embeddings import MODEL, embed
from backend.models import Paper, PaperChunk


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=500, pattern=r"\S")
    mode: Literal["vector", "hybrid", "graph"] = "graph"
    limit: int = Field(default=5, ge=1, le=10)


class Passage(BaseModel):
    paper_id: int
    title: str
    chunk_id: int
    page_number: int
    chunk_index: int
    content: str


VECTOR = """
CALL db.index.vector.queryNodes('gs_vector', $pool, $vector) YIELD node, score
WHERE node.embedding_model = $model
RETURN node.chunk_id AS id, node.embedding_hash AS digest ORDER BY score DESC, id
"""
TEXT = """
CALL db.index.fulltext.queryNodes('gs_text', $terms, {limit: $pool}) YIELD node, score
WHERE node.embedding_model = $model
RETURN node.chunk_id AS id, node.embedding_hash AS digest ORDER BY score DESC, id
"""
EXPAND = """
UNWIND $seeds AS seed
MATCH (origin:Chunk {chunk_id: seed})-[:MENTIONS]->(topic:Concept)
WITH DISTINCT topic LIMIT 20
CALL (topic) {
    MATCH (topic)<-[:MENTIONS]-(neighbor:Chunk)
    WHERE neighbor.embedding_model = $model
    RETURN neighbor LIMIT 30
}
RETURN neighbor.chunk_id AS id, neighbor.embedding_hash AS digest, count(DISTINCT topic) AS shared
ORDER BY shared DESC, id LIMIT $pool
"""


def retrieve(db, graph, request: Question) -> list[Passage]:
    pool = max(20, request.limit * 4)
    scores = defaultdict(float)
    digests = {}

    def rank(statement: str, weight: float, **params) -> None:
        rows = graph.run(Query(statement, timeout=10), pool=pool, model=MODEL, **params)
        for position, row in enumerate(rows, start=1):
            scores[row["id"]] += weight / (20 + position)
            digests[row["id"]] = row["digest"]

    rank(VECTOR, 1, vector=embed([request.question])[0])
    words = re.findall(r"\w+", request.question.casefold())[:32]
    if request.mode != "vector" and words:
        rank(TEXT, 1, terms=" OR ".join(f'"{word}"' for word in words))
    if request.mode == "graph" and scores:
        seeds = sorted(scores, key=scores.get, reverse=True)[:5]
        rank(EXPAND, 0.45, seeds=seeds)
    if not scores:
        return []
    records = db.execute(
        select(PaperChunk, Paper.title).join(Paper).where(PaperChunk.id.in_(list(scores)))
    )
    verified = {}
    for chunk, title in records:
        if hashlib.sha256(chunk.content.encode()).hexdigest() == digests[chunk.id]:
            verified[chunk.id] = Passage(
                paper_id=chunk.paper_id, title=title, chunk_id=chunk.id, content=chunk.content,
                page_number=chunk.page_number, chunk_index=chunk.chunk_index,
            )
    ordered = sorted(verified, key=lambda key: (-scores[key], key))
    return [verified[key] for key in ordered[:request.limit]]
