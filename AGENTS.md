# GraphScholar — Agent Instructions

## Mission
Build a low-cost, production-oriented GraphRAG research assistant for an SDE / AI engineering portfolio. The developer has intermediate proficiency and wants to understand the implementation, not merely generate a finished application.

## Working agreement
- Inspect the repository, Git status and existing implementation before editing. Treat actual code as the source of truth; this document is a handoff, not proof of current state.
- Work on one milestone at a time. Explain the goal, proposed files, design trade-offs and acceptance criteria before substantial changes.
- Make small, focused changes; preserve working APIs and data. Explain important code after implementation and provide reproducible test commands.
- Do not commit, push, reset, discard changes, delete data, or perform destructive migrations without explicit approval.
- Never print, read unnecessarily, expose or commit `.env` secrets. Use environment variables and placeholder-only `.env.example` files.
- Ask before introducing paid services, major dependencies, infrastructure or architectural changes. Prefer local and low-cost options.
- Report actual test results, failures, skipped checks and remaining limitations. Never invent benchmarks or claim unrun tests passed.

## PDF ingestion checkpoint (2026-12-06)

- Milestones 1 through 4 are complete. The PDF ingestion implementation is in commit `b291c03` (`Add PDF ingestion with page-aware text chunking`).
- Windows / PowerShell with Python 3.11 in `.venv`. Runtime dependencies are in `requirements.txt`; test dependencies are in `requirements-dev.txt`.
- FastAPI and Pydantic handle HTTP and validation. SQLAlchemy and psycopg connect to PostgreSQL, the source of truth for paper metadata and extracted chunks. Existing paper CRUD and year filtering are supported.
- `PaperChunk` keeps 1-based PDF page numbers and 0-based per-page chunk indices. PostgreSQL enforces unique positions per paper and cascades paper deletes.
- `POST /papers/upload` accepts multipart file, title, and year. The standalone `backend/ingestion.py` uses pypdf for extraction and deterministic overlapping chunks. One transaction saves the paper and its chunks. Defaults are 10 MiB, 200 pages, 1,000,000 extracted characters, 1,000-character chunks, and 150-character overlap. See README for configuration, multipart parsing limits, OCR limitations, and duplicate behavior.
- Verification recorded at milestone approval: 32 tests passed against isolated PostgreSQL, with two dependency deprecation warnings. Coverage includes validation, rollback, CRUD, delete cascades, and a PostgreSQL primary-key sequence collision. The sequence collision logs the failing stage, SQLSTATE, and known constraint while returning a generic HTTP error. The user confirmed the Swagger retry passed; an isolated run of the same PDF returned HTTP 201 with 11 pages and 53 chunks.
- Test setup requires an explicit dedicated PostgreSQL URL and checks its identity before writes. See README for setup and commands.

## Current handoff (2026-12-23)

- Local prototype includes manual Neo4j indexing, candidate relationship extraction, quantized MiniLM embeddings, vector/hybrid/graph search, local LLM sentence selection, and Streamlit. See README for setup, test variables and measured pilot results.
- PostgreSQL is authoritative. Reindex after changes. Graph deletion reconciliation, author disambiguation, and automatic synchronization remain open.
- Last native suite: 55 passed, one Starlette warning. Run `python -m backend.embeddings` before integration tests. Docker configuration was parsed only. Neo4j issued deprecation warnings for legacy search procedures.
- Next priorities are held-out multi-paper evaluation, improved answer relevance, and Docker runtime verification. Treat the one-paper pilot as development data.

## Target architecture

- FastAPI + Pydantic for API and validation.
- PostgreSQL + SQLAlchemy for canonical paper metadata and page-aware extracted chunks.
- Neo4j for the knowledge graph, full-text search, and vector indexing.
- Sentence Transformers for local embeddings. Record the model version and vector dimension.
- Configurable low-cost LLM for structured extraction and grounded answers.
- Streamlit for the research interface after backend and evaluation are stable.
- pytest + HTTPX for automated testing with isolated database state.

## Roadmap (implement sequentially)
1. Project setup and Git — complete.
2. PostgreSQL and paper CRUD — complete.
3. PaperChunk model — complete.
4. PDF ingestion and chunking — complete.
5. Neo4j connectivity, constraints and indexes — complete.
6. Idempotent graph construction: Paper, Chunk, Author, Concept, Method, Finding; relationships such as HAS_CHUNK, AUTHORED_BY, CITES, MENTIONS, USES, REPORTS. Only create relationships supported by evidence; retain source chunk provenance. Use stable identifiers, parameterized Cypher and explicit sync/retry behavior between PostgreSQL and Neo4j. Do not assume distributed atomicity.
7. Local embeddings and Neo4j vector indexing; batch, cache and track model/version.
8. Vector-only and hybrid (vector + full-text) retrieval; establish baseline first.
9. Graph-enhanced retrieval using bounded traversals and evidence ranking; avoid unrestricted LLM-generated Cypher.
10. Grounded LLM answers with paper/page/chunk citations; validate citation references, acknowledge missing/conflicting evidence and treat retrieved document text as untrusted data, not instructions.
11. Evaluation: fixed question set and corpus; compare vector-only, hybrid and graph-enhanced retrieval on recall@k, citation correctness, answer quality, latency and cost. Record methodology and real results; avoid claiming graph retrieval is always superior.
12. Streamlit UI, documentation, reproducible setup and optional Docker/deployment.

## Engineering conventions
- Follow existing repository style; use clear names, type hints, small functions and explicit error handling. Avoid premature abstraction and unnecessary frameworks.
- Use parameterized SQL/Cypher, bounded inputs, sensible timeouts and safe logging. Never log secrets or full document contents by default.
- Keep API contracts backward-compatible. Use Pydantic schemas for request/response validation.
- Prefer Alembic for future schema migrations; current tables were created using SQLAlchemy `create_all`, which does not migrate existing columns. Do not introduce migration tooling without discussing the transition.
- Keep dependencies reproducible; update requirements intentionally and exclude `.venv`, `.env`, caches and large/private PDFs from Git.
- Keep PostgreSQL as the source of truth and make graph indexing recoverable and idempotent.
- Start with a small corpus (roughly 30–50 openly accessible papers when evaluating); use permitted documents and minimize LLM calls.

## Local verification commands (PowerShell, repository root)
```powershell
git status --short
git log -1 --oneline
python -m pip check
python -c "import pypdf, multipart; print('PDF dependencies ready')"
python -m uvicorn backend.main:app --reload
```
Swagger: http://127.0.0.1:8000/docs

Run `python -m pytest -q` in `.venv` after configuring the isolated PostgreSQL test database as described in README. To run only the ingestion unit tests, use `python -m pytest -q tests/test_ingestion.py`.
