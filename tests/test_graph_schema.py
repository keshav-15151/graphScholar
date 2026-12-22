from uuid import uuid4

import pytest
from neo4j.exceptions import ConstraintError

from backend.graph_schema import initialize_schema


def test_schema_is_repeatable_and_enforces_unique_ids(isolated_graph):
    driver, database = isolated_graph
    initialize_schema(driver, database)
    initialize_schema(driver, database)
    with driver.session(database=database) as session:
        for label, prop in [
            ("Paper", "paper_id"), ("Chunk", "chunk_id"),
            ("Author", "author_id"), ("Concept", "concept_id"),
        ]:
            with pytest.raises(ConstraintError):
                with session.begin_transaction() as transaction:
                    transaction.run(
                        f"UNWIND [1, 2] AS item CREATE (:{label} {{{prop}: $id}})",
                        id=str(uuid4()),
                    ).consume()
                    transaction.rollback()
