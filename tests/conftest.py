import os
from io import BytesIO
from uuid import uuid4

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


@pytest.fixture
def make_pdf():
    def build(*pages: str, encrypted: bool = False) -> bytes:
        writer = PdfWriter()
        for text in pages:
            page = writer.add_blank_page(width=300, height=300)
            if text:
                font = DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                })
                page[NameObject("/Resources")] = DictionaryObject({
                    NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
                })
                stream = DecodedStreamObject()
                stream.set_data(f"BT /F1 12 Tf 20 250 Td ({text}) Tj ET".encode("ascii"))
                page.replace_contents(stream)
        if encrypted:
            writer.encrypt("fixture-password")
        output = BytesIO()
        writer.write(output)
        return output.getvalue()

    return build


@pytest.fixture(scope="session")
def test_engine():
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError, SQLAlchemyError

    configured_url = os.environ.get("GRAPHSCHOLAR_TEST_DATABASE_URL")
    if not configured_url:
        pytest.fail("Set GRAPHSCHOLAR_TEST_DATABASE_URL to a dedicated test PostgreSQL database.")
    try:
        url = make_url(configured_url)
    except ArgumentError:
        pytest.fail("Invalid test database URL.", pytrace=False)
    if (
        url.drivername != "postgresql+psycopg"
        or not (url.database or "").startswith("graphscholar_test_")
    ):
        pytest.fail("Use postgresql+psycopg and a database named graphscholar_test_*.")

    from backend.database import engine as development_engine

    if url.database == development_engine.url.database:
        pytest.fail("Test database name matches the development database.")
    engine = create_engine(url, connect_args={"connect_timeout": 5}, hide_parameters=True)
    try:
        try:
            with development_engine.connect() as development, engine.connect() as candidate:
                development.exec_driver_sql("SET TRANSACTION READ ONLY")
                candidate.exec_driver_sql("SET TRANSACTION READ ONLY")
                development_name = development.exec_driver_sql("SELECT current_database()").scalar_one()
                candidate_name = candidate.exec_driver_sql("SELECT current_database()").scalar_one()
        except SQLAlchemyError:
            pytest.fail("Could not verify both PostgreSQL identities using read-only connections.", pytrace=False)
        if candidate_name == development_name or candidate_name != url.database:
            pytest.fail("Test database identity is unsafe or differs from the supplied URL.")
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def api(test_engine):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session
    from sqlalchemy.schema import CreateSchema

    from backend.main import app, get_db
    from backend.models import Base

    schema = f"ingestion_{uuid4().hex}"
    with test_engine.connect() as connection, connection.begin() as transaction:
        connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
        connection.execute(CreateSchema(schema))
        connection.execution_options(schema_translate_map={None: schema})
        Base.metadata.create_all(connection)

        def session_factory():
            return Session(bind=connection, join_transaction_mode="create_savepoint")

        def override_db():
            with session_factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_db
        try:
            with TestClient(app) as client:
                yield client, session_factory
        finally:
            app.dependency_overrides.pop(get_db)
            transaction.rollback()


@pytest.fixture
def isolated_graph():
    from backend.graph_database import GraphConfig, verify_connection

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
        yield driver, database
