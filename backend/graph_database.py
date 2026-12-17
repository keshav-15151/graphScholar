import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from neo4j import Driver, GraphDatabase, Query
from neo4j.exceptions import DriverError, Neo4jError


@dataclass(frozen=True)
class GraphConfig:
    uri: str
    username: str
    password: str = field(repr=False)
    database: str

    @classmethod
    def from_environment(cls) -> "GraphConfig":
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        keys = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE")
        missing = [key for key in keys if not os.getenv(key, "").strip()]
        if missing:
            raise ValueError("Missing configuration: " + ", ".join(missing))
        return cls(*(os.environ[key] for key in keys))

    def open_driver(self) -> Driver:
        return GraphDatabase.driver(
            self.uri,
            auth=(self.username, self.password),
            connection_timeout=5,
            connection_acquisition_timeout=10,
            max_transaction_retry_time=5,
        )


def verify_connection(driver: Driver, database: str) -> None:
    driver.verify_connectivity()
    with driver.session(database=database) as session:
        session.run(Query("RETURN 1 AS ready", timeout=5)).single(strict=True)


if __name__ == "__main__":
    try:
        config = GraphConfig.from_environment()
        with config.open_driver() as driver:
            verify_connection(driver, config.database)
    except (DriverError, Neo4jError, ValueError, OSError) as error:
        raise SystemExit(f"Neo4j connection failed ({type(error).__name__}). Check configuration and server status.") from None
    print("Neo4j connection and database query succeeded.")
