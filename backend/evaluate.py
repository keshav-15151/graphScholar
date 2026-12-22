import argparse
import json
from statistics import mean
from time import perf_counter

from backend.answers import answer_question
from backend.database import SessionLocal
from backend.graph_database import GraphConfig
from backend.retrieval import Question, retrieve


CASES = [
    ("How many students were interviewed?", [1], "20"),
    ("Which data collection instrument was used?", [1, 19, 46], "interview"),
    ("What online resources and mobile apps did students use?", [28], "online"),
    ("What did students use their smartphones and tablet computers for?", [42], "smartphones"),
    ("How often was the interview conducted?", [46], "once"),
]


def evaluate(db, graph, mode: str, answers: bool) -> dict:
    recalls, latencies, quality, citation_hits = [], [], [], []
    cited = 0
    for question, expected, keyword in CASES:
        started = perf_counter()
        passages = retrieve(db, graph, Question(question=question, mode=mode, limit=5))
        latencies.append(1000 * (perf_counter() - started))
        found = {item.chunk_id for item in passages if item.paper_id == 7}
        recalls.append(len(found.intersection(expected)) / len(expected))
        if answers:
            result = answer_question(question, passages)
            cited += len(result.citations)
            citation_hits.extend(key in expected for key in result.citations)
            quality.append(keyword in result.answer.casefold() and bool(set(expected).intersection(result.citations)))
    return {
        "mode": mode, "questions": len(CASES), "recall@5": round(mean(recalls), 3),
        "mean_search_ms": round(mean(latencies), 1), "citations": cited,
        "gold_citation_precision": round(mean(citation_hits), 3) if citation_hits else None,
        "keyword_and_gold_source_rate": mean(quality) if answers else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local pilot on the 53 indexed chunks of paper 7.")
    parser.add_argument("--answers", action="store_true")
    args = parser.parse_args()
    config = GraphConfig.from_environment()
    with SessionLocal() as db, config.open_driver() as driver, driver.session(database=config.database) as graph:
        ids = graph.run("MATCH (c:Chunk) WHERE c.embedding IS NOT NULL RETURN c.chunk_id ORDER BY c.chunk_id").value()
        if ids != list(range(1, 54)):
            raise SystemExit("This pilot requires the original 53 indexed chunks. Adapt CASES for another corpus.")
        retrieve(db, graph, Question(question="warm up"))
        for mode in ("vector", "hybrid", "graph"):
            print(json.dumps(evaluate(db, graph, mode, args.answers)), flush=True)
