import pytest

from backend.author_extraction import extract_authors


def test_extract_wrapped_title_with_journal_header():
    content = "Journal Header\nLearners’ use of\nmobile devices\nMariusz Kruk\nUniversity of Example"
    assert extract_authors("Learners' use of mobile devices", content) == ["Mariusz Kruk"]


def test_multiple_authors_and_repeated_names():
    content = "Study\nMaría López and J. O’Neil\nMaría López\nAbstract"
    assert extract_authors("Study", content) == ["María López", "J. O’Neil"]


@pytest.mark.parametrize("content", [
    "", "Other Title\nJohn Smith\nUniversity of Example",
    "Study\nExample University\nAbstract",
    "Study\nJohn Smith", "Study\nJohn Smith, PhD\nAbstract",
    "Study\nAbstract\nJohn Smith\nExample University",
])
def test_ambiguous_or_missing_byline(content):
    assert extract_authors("Study", content) == []
