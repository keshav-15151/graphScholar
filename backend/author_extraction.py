import argparse
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.models import Paper, PaperChunk


def normalize_title(text: str) -> str:
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))


def looks_like_name(name: str) -> bool:
    words = name.split()
    if not 2 <= len(words) <= 6:
        return False
    excluded = {
        "university", "institute", "department", "college", "school", "research",
        "abstract", "faculty", "journal", "laboratory", "center", "centre", "and",
    }
    for word in words:
        if word.casefold() in excluded:
            return False
        if word in {"de", "van", "von", "der", "da", "del"}:
            continue
        if not word[0].isupper():
            return False
        if len(word) == 2 and word.endswith("."):
            continue
        if not all(part.isalpha() for part in re.split("[-'’]", word)):
            return False
    return True


def extract_authors(title: str, content: str) -> list[str]:
    """Find a byline between a complete title and an affiliation or abstract."""
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    target = normalize_title(title)
    if not target:
        return []
    for end in range(len(lines)):
        if not any(
            normalize_title(" ".join(lines[start:end + 1])) == target
            for start in range(max(0, end - 9), end + 1)
        ):
            continue
        names = []
        for line in lines[end + 1:end + 7]:
            if re.search(r"\b(university|institute|department|college|faculty|school)\b", line, re.I) or re.fullmatch(
                r"abstract[:.]?", line, re.I
            ):
                return list(dict.fromkeys(names))
            candidates = re.split(r"\s*(?:[,;&]|\band\b)\s*", line)
            if not all(looks_like_name(name) for name in candidates):
                return []
            names.extend(candidates)
        return []
    return []


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview first-page author candidates.")
    parser.add_argument("--paper-id", type=int, required=True)
    parser.add_argument("--sync", action="store_true", help="Save byline candidates to Neo4j")
    args = parser.parse_args()
    paper_id = args.paper_id
    if not 1 <= paper_id <= 2147483647:
        parser.error("Supply a positive PostgreSQL integer ID")
    try:
        from backend.database import SessionLocal

        with SessionLocal() as session:
            row = session.execute(
                select(Paper.title, PaperChunk.id, PaperChunk.content)
                .outerjoin(PaperChunk, (PaperChunk.paper_id == Paper.id)
                           & (PaperChunk.page_number == 1) & (PaperChunk.chunk_index == 0))
                .where(Paper.id == paper_id)
            ).one_or_none()
    except (SQLAlchemyError, KeyError, ValueError):
        raise SystemExit("Could not read paper. Check PostgreSQL configuration.") from None
    if row is None:
        raise SystemExit(f"Paper {paper_id} was not found.")
    title, chunk_id, content = row
    authors = extract_authors(title, content or "")
    if not authors:
        print("No clear byline found in the first chunk of PDF page 1.")
        return
    print(f"Paper {paper_id}, PDF page 1, chunk index 0, chunk ID {chunk_id}")
    for author in authors:
        print(f"Author candidate: {author}")
    if args.sync:
        from backend.author_sync import sync_authors

        try:
            count = sync_authors(paper_id, title, chunk_id, content, authors)
        except RuntimeError as error:
            raise SystemExit(str(error)) from None
        print(f"Synced {count} author candidates to Neo4j.")


if __name__ == "__main__":
    main()
