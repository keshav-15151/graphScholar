import pytest

from backend import graph_database


def test_graph_config(monkeypatch):
    monkeypatch.setattr(graph_database, "load_dotenv", lambda path: None)
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.setenv("NEO4J_USERNAME", "test-user")
    monkeypatch.setenv("NEO4J_PASSWORD", "secret-marker")
    monkeypatch.setenv("NEO4J_DATABASE", "example")
    config = graph_database.GraphConfig.from_environment()
    assert config.database == "example"
    assert "secret-marker" not in repr(config)
    monkeypatch.delenv("NEO4J_PASSWORD")
    with pytest.raises(ValueError, match="NEO4J_PASSWORD"):
        graph_database.GraphConfig.from_environment()
