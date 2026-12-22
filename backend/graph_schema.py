from neo4j import Driver, Query
from neo4j.exceptions import DriverError, Neo4jError

from backend.graph_database import GraphConfig, verify_connection


UNIQUE_IDS = {
    "gs_paper_id": ("Paper", "paper_id"),
    "gs_chunk_id": ("Chunk", "chunk_id"),
    "gs_author_id": ("Author", "author_id"),
    "gs_concept_id": ("Concept", "concept_id"),
    "gs_method_id": ("Method", "method_id"),
    "gs_finding_id": ("Finding", "finding_id"),
}


def initialize_schema(driver: Driver, database: str) -> None:
    if database.lower() == "system":
        raise ValueError("Select a user database")
    with driver.session(database=database) as session:
        for name, (label, prop) in UNIQUE_IDS.items():
            statement = (
                f"CREATE CONSTRAINT {name} IF NOT EXISTS "
                f"FOR (node:{label}) REQUIRE node.{prop} IS UNIQUE"
            )
            session.run(Query(statement, timeout=30)).consume()
        session.run(Query(
            "CREATE RANGE INDEX gs_chunk_paper_id IF NOT EXISTS "
            "FOR (chunk:Chunk) ON (chunk.paper_id)", timeout=30
        )).consume()
        session.run(Query(
            "CREATE FULLTEXT INDEX gs_text IF NOT EXISTS FOR (c:Chunk) ON EACH [c.content]",
            timeout=30,
        )).consume()
        session.run(Query(
            "CREATE VECTOR INDEX gs_vector IF NOT EXISTS FOR (c:Chunk) ON c.embedding "
            "OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}",
            timeout=30,
        )).consume()
        for name in (*UNIQUE_IDS, "gs_chunk_paper_id", "gs_text", "gs_vector"):
            session.run(Query("CALL db.awaitIndex($name, 30)", timeout=35), name=name).consume()

        constraints = session.run(
            "SHOW CONSTRAINTS YIELD name, type, entityType, labelsOrTypes, properties"
        )
        actual = {
            row["name"]: (row["labelsOrTypes"], row["properties"])
            for row in constraints
            if row["entityType"] == "NODE"
            and row["type"] in {"UNIQUENESS", "NODE_PROPERTY_UNIQUENESS"}
        }
        for name, (label, prop) in UNIQUE_IDS.items():
            if actual.get(name) != ([label], [prop]):
                raise RuntimeError(f"Missing or conflicting constraint: {name}")

        indexes = session.run(
            "SHOW INDEXES YIELD name, type, state, entityType, labelsOrTypes, properties"
        )
        online = {
            row["name"]: (row["labelsOrTypes"], row["properties"])
            for row in indexes
            if row["type"] == "RANGE" and row["state"] == "ONLINE" and row["entityType"] == "NODE"
        }
        if online.get("gs_chunk_paper_id") != (["Chunk"], ["paper_id"]):
            raise RuntimeError("Missing or conflicting chunk paper index")


if __name__ == "__main__":
    try:
        config = GraphConfig.from_environment()
        with config.open_driver() as driver:
            verify_connection(driver, config.database)
            initialize_schema(driver, config.database)
    except (DriverError, Neo4jError, ValueError, OSError, RuntimeError) as error:
        raise SystemExit(f"Neo4j schema setup failed ({type(error).__name__}). Check permissions and schema definitions.") from None
    print("Graph constraints and search indexes are ready.")
