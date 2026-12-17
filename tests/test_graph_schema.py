import os
from uuid import uuid4

import pytest
from neo4j.exceptions import ConstraintError

from backend.graph_database import GraphConfig, verify_connection
from backend.graph_schema import initialize_schema


def test_schema_is_repeatable_and_enforces_unique_ids():
    database = os.getenv("GRAPHSCHOLAR_NEO4J_TEST_DATABASE")
    if not database:
        pytest.skip("Set GRAPHSCHOLAR_NEO4J_TEST_DATABASE to run Neo4j integration tests")
    config = GraphConfig.from_environment()
    if database != "graphscholar-test" or database == config.database.lower():
        pytest.fail("A separate graphscholar-test database is required")
    with config.open_driver() as driver:
        verify_connection(driver, database)
        with driver.session(database="system") as session:
            identities = session.run(
                "SHOW DATABASES YIELD name, aliases, currentStatus "
                "WHERE currentStatus = 'online' RETURN name, aliases"
            ).data()
        names = {
            alias.lower(): row["name"]
            for row in identities
            for alias in [row["name"], *row["aliases"]]
        }
        assert names.get(database) == database
        assert names.get(config.database.lower()) not in (None, database)
        initialize_schema(driver, database)
        initialize_schema(driver, database)
        with driver.session(database=database) as session:
            for label, prop in [("Paper", "paper_id"), ("Chunk", "chunk_id")]:
                with pytest.raises(ConstraintError):
                    with session.begin_transaction() as transaction:
                        transaction.run(
                            f"UNWIND [1, 2] AS item CREATE (:{label} {{{prop}: $id}})",
                            id=str(uuid4()),
                        ).consume()
                        transaction.rollback()
