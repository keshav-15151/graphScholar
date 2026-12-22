import argparse
import hashlib
import re

from neo4j import ManagedTransaction, unit_of_work
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.author_extraction import extract_authors, normalize_title
from backend.author_sync import write_authors
from backend.concept_extraction import extract_concepts
from backend.concept_sync import build_mentions, write_mentions
from backend.embeddings import MODEL, embed
from backend.graph_database import GraphConfig
from backend.graph_sync import read_paper, write_paper
from backend.models import Paper


METHODS = {
    "interview": r"interviews?|interviewed",
    "survey": r"surveys?|surveyed",
    "questionnaire": r"questionnaires?",
    "experiment": r"experiments?|experimental design",
    "regression analysis": r"regression analysis",
    "thematic analysis": r"thematic analysis",
    "case study": r"case stud(?:y|ies)",
}


def extract_claims(paper: dict, titles: list[tuple[int, str]]) -> dict:
    methods, findings, citations = [], [], []
    references = False
    seen = set()
    for chunk in sorted(paper["chunks"], key=lambda row: (row["page_number"], row["chunk_index"])):
        parts = re.split(r"(?im)^\s*(?:references|bibliography)\s*$", chunk["content"], maxsplit=1)
        body = "" if references else parts[0]
        if references or len(parts) == 2:
            references = True
            reference = " " + normalize_title(parts[-1]) + " "
            for target, title in titles:
                normalized = normalize_title(title)
                if target != paper["paper_id"] and len(normalized.split()) >= 5 and f" {normalized} " in reference:
                    citations.append({"target": target, "source": chunk["chunk_id"]})
        for sentence in re.split(r"(?<=[.!?])\s+", " ".join(body.split())):
            if not 30 <= len(sentence) <= 500 or sentence[-1] not in ".!?":
                continue
            if sentence in seen:
                continue
            seen.add(sentence)
            evidence = {"source": chunk["chunk_id"], "text": sentence}
            if re.search(r"\b(we|participants?|study|data|researchers?|conducted|collected)\b", sentence, re.I):
                for method, pattern in METHODS.items():
                    if re.search(rf"\b(?:{pattern})\b", sentence, re.I):
                        methods.append({**evidence, "name": method})
            if re.search(r"\b(?:results?|findings?|study|analysis|data|we) (?:also )?(?:show(?:ed|s)?|found|revealed|indicate[ds]?|suggest(?:ed|s)?)\b", sentence, re.I):
                digest = hashlib.sha256(sentence.encode()).hexdigest()
                findings.append({**evidence, "id": f"{paper['paper_id']}:{digest}"})
    return {"methods": methods, "findings": findings, "citations": citations}


@unit_of_work(timeout=90)
def store_index(tx: ManagedTransaction, paper: dict, vectors: list[dict], claims: dict) -> None:
    write_paper(tx, paper)
    for start in range(0, len(vectors), 100):
        tx.run("""
            UNWIND $rows AS row MATCH (c:Chunk {chunk_id: row.id})
            SET c.embedding = row.vector, c.embedding_model = $model, c.embedding_hash = row.hash
        """, rows=vectors[start:start + 100], model=MODEL).consume()
    byline = next((row for row in paper["chunks"] if row["page_number"] == 1 and row["chunk_index"] == 0), None)
    if byline:
        names = extract_authors(paper["title"], byline["content"])
        write_authors(tx, paper["paper_id"], paper["title"], byline["chunk_id"], byline["content"], names)
    write_mentions(tx, paper["paper_id"], build_mentions(paper, extract_concepts(paper["chunks"])))
    statements = {
        "methods": """
            MERGE (m:Method {method_id: row.name}) SET m.name = row.name
            MERGE (p)-[r:USES {source_chunk_id: row.source}]->(m)
            SET r.evidence = row.text, r.status = 'candidate'
        """,
        "findings": """
            MERGE (f:Finding {finding_id: row.id}) SET f.text = row.text
            MERGE (p)-[r:REPORTS {source_chunk_id: row.source}]->(f)
            SET r.status = 'candidate'
        """,
        "citations": """
            MATCH (other:Paper {paper_id: row.target})
            MERGE (p)-[r:CITES {source_chunk_id: row.source}]->(other)
            SET r.status = 'candidate'
        """,
    }
    for key, statement in statements.items():
        tx.run("UNWIND $rows AS row MATCH (p:Paper {paper_id: $id})-[:HAS_CHUNK]->"
               "(:Chunk {chunk_id: row.source}) " + statement,
               rows=claims[key], id=paper["paper_id"]).consume()


def index_paper(db: Session, graph, paper_id: int) -> dict:
    paper = read_paper(db, paper_id)
    titles = db.execute(select(Paper.id, Paper.title)).all()
    cached = dict(graph.run("""
        MATCH (c:Chunk {paper_id: $id}) WHERE c.embedding_model = $model AND size(c.embedding) = 384
        RETURN c.chunk_id, c.embedding_hash
    """, id=paper_id, model=MODEL).values())
    pending = []
    for chunk in paper["chunks"]:
        digest = hashlib.sha256(chunk["content"].encode()).hexdigest()
        if cached.get(chunk["chunk_id"]) != digest:
            pending.append((chunk, digest))
    embeddings = embed([chunk["content"] for chunk, _ in pending]) if pending else []
    vectors = [{"id": chunk["chunk_id"], "hash": digest, "vector": vector}
               for (chunk, digest), vector in zip(pending, embeddings, strict=True)]
    claims = extract_claims(paper, titles)
    graph.execute_write(store_index, paper, vectors, claims)
    return {"paper_id": paper_id, "chunks": len(paper["chunks"]), "embedded": len(vectors),
            "method_candidates": len(claims["methods"]), "finding_candidates": len(claims["findings"])}


if __name__ == "__main__":
    from backend.database import SessionLocal

    parser = argparse.ArgumentParser()
    parser.add_argument("--paper-id", type=int, required=True)
    args = parser.parse_args()
    try:
        config = GraphConfig.from_environment()
        with SessionLocal() as db, config.open_driver() as driver, driver.session(database=config.database) as graph:
            print(index_paper(db, graph, args.paper_id))
    except Exception as error:
        raise SystemExit(f"Indexing failed ({type(error).__name__}). Check paper ID, schema and models.") from None
