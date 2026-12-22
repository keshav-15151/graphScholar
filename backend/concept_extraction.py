import argparse
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError

from backend.graph_sync import PaperNotFound, read_paper


STOP_WORDS = frozenset("""
a an and are as at be been being but by can could did do does for from had has have
he her his how i if in into is it its may more most my no not of on or other our
she so some such than that the their them there these they this those to was we
were what when where which who will with would you your also one two used use using
""".split())
TOKEN = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*|[^\s]", re.UNICODE)


@dataclass(frozen=True)
class Evidence:
    page_number: int
    chunk_index: int
    chunk_id: int


def extract_concepts(chunks: list[dict], limit: int = 10) -> list[tuple[str, list[Evidence]]]:
    if not 1 <= limit <= 50:
        raise ValueError("Limit must be between 1 and 50")
    opening_lines = Counter(
        chunk["content"].partition("\n")[0].strip().casefold()
        for chunk in chunks
        if chunk["chunk_index"] == 0 and "\n" in chunk["content"]
    )
    page_count = len({chunk["page_number"] for chunk in chunks})
    matches = defaultdict(dict)
    for chunk in sorted(chunks, key=lambda item: (item["page_number"], item["chunk_index"])):
        source = Evidence(chunk["page_number"], chunk["chunk_index"], chunk["chunk_id"])
        window = []
        content = chunk["content"].casefold()
        first, separator, body = content.partition("\n")
        repeats = opening_lines[first.strip()]
        if source.chunk_index == 0 and separator and repeats >= 3 and repeats * 2 > page_count:
            content = body
        for token in TOKEN.findall(content):
            if len(token) < 2 or token in STOP_WORDS:
                window.clear()
                continue
            window = [*window[-2:], token]
            for size in range(2, len(window) + 1):
                phrase = " ".join(window[-size:])
                matches[phrase].setdefault(source.page_number, source)

    repeated = [phrase for phrase, pages in matches.items() if len(pages) >= 2]
    repeated.sort(key=lambda phrase: (-len(matches[phrase]), -len(phrase.split()), phrase))
    results = []
    for phrase in repeated:
        if any(
            f" {phrase} " in f" {selected} " and len(matches[phrase]) == len(evidence)
            for selected, evidence in results
        ):
            continue
        results.append((phrase, list(matches[phrase].values())))
        if len(results) == limit:
            break
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview recurring phrases with PDF evidence.")
    parser.add_argument("--paper-id", type=int, required=True)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--sync", action="store_true", help="Save candidate mentions to Neo4j")
    args = parser.parse_args()
    if not 1 <= args.paper_id <= 2147483647:
        parser.error("Supply a positive PostgreSQL integer ID")
    if not 1 <= args.limit <= 50:
        parser.error("--limit must be between 1 and 50")
    try:
        from backend.database import SessionLocal

        with SessionLocal() as session:
            paper = read_paper(session, args.paper_id)
    except PaperNotFound as error:
        raise SystemExit(str(error)) from None
    except (SQLAlchemyError, KeyError, ValueError):
        raise SystemExit("Could not read paper. Check PostgreSQL configuration.") from None
    results = extract_concepts(paper["chunks"], args.limit)
    if not results:
        print("No candidate phrases appeared on at least two PDF pages.")
    for phrase, sources in results:
        references = ", ".join(
            f"p{source.page_number}/chunk-id={source.chunk_id}" for source in sources
        )
        print(f"{phrase} ({len(sources)} pages)  {references}")
    if args.sync and results:
        from backend.concept_sync import sync_concepts

        try:
            count = sync_concepts(paper, results)
        except RuntimeError as error:
            raise SystemExit(str(error)) from None
        print(f"Synced {len(results)} candidate phrases and {count} evidence links.")


if __name__ == "__main__":
    main()
