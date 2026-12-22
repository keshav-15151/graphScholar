import pytest

from backend.concept_extraction import Evidence, extract_concepts


def chunk(page, text, index=0):
    return {"page_number": page, "chunk_index": index, "chunk_id": page * 10 + index, "content": text}


def test_overlap_counts_once_per_page_and_keeps_first_source():
    chunks = [
        chunk(3, "Mobile devices", 1),
        chunk(1, "mobile devices. mobile devices"),
        chunk(3, "MOBILE\ndevices"),
    ]
    assert extract_concepts(chunks) == [
        ("mobile devices", [Evidence(1, 0, 10), Evidence(3, 0, 30)])
    ]


def test_repeated_header_removed_only_at_page_start():
    chunks = [chunk(page, "Journal Header\nMobile devices") for page in (1, 2, 3)]
    chunks.extend(chunk(page, "Journal Header", 1) for page in (1, 2))
    assert [(name, len(hits)) for name, hits in extract_concepts(chunks)] == [
        ("mobile devices", 3), ("journal header", 2)
    ]


def test_rank_and_suppress_redundant_subphrases():
    chunks = [chunk(page, "foreign language learning. mobile phones") for page in (1, 2)]
    chunks.append(chunk(3, "mobile phones"))
    assert [name for name, _ in extract_concepts(chunks)] == [
        "mobile phones", "foreign language learning"
    ]
    assert extract_concepts(chunks, 1) == extract_concepts(chunks)[:1]


def test_no_cross_boundary_or_single_page_matches():
    chunks = [chunk(page, "mobile. devices and language") for page in (1, 2)]
    chunks.append(chunk(1, "learning strategies", 1))
    assert extract_concepts(chunks) == []
    assert extract_concepts([]) == []
    with pytest.raises(ValueError):
        extract_concepts(chunks, 0)
