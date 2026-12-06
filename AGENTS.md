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

## Current handoff (2026-12-06)
- Windows / PowerShell; project uses `.venv`. Use the existing Python environment; do not upgrade Python without a reason.
- Existing backend: FastAPI, PostgreSQL, SQLAlchemy, psycopg, Pydantic, Uvicorn, python-dotenv.
- Last reported Git commit: `3e9ea7d` — Add PostgreSQL integration and paper CRUD APIs. Branch `main` was synced with `origin/main` before recent local changes.
- Existing files: `backend/main.py`, `backend/models.py`, `backend/schemas.py`, `backend/database.py`, `backend/test_db.py`, `backend/__init__.py`, `requirements.txt`, `.gitignore`, `.env`, `data/`.
- Paper CRUD and year filtering are implemented. Server and Swagger were reported working.
- `Paper` has integer `id`, required `title` (max 255 characters), required `year`.
- `PaperChunk` was recently added with `id`, `paper_id`, `page_number`, `chunk_index`, `content`, a foreign key with delete cascade, and uniqueness on `(paper_id, page_number, chunk_index)`. Relationship uses delete-orphan cascade. User reported successful table creation and model verification. Inspect actual code and schema before relying on this.
- `requirements.txt` was previously untracked; verify current status. `pypdf` and `python-multipart` are listed; import verification remains pending.
- PDF upload, Neo4j, embeddings, retrieval, LLM integration, evaluation and UI have not yet been implemented according to the handoff.

## Target architecture
- FastAPI + Pydantic: API and validation.
- PostgreSQL + SQLAlchemy: canonical paper metadata and page-aware extracted chunks.
- Neo4j: knowledge graph, full-text search and vector index; avoid a separate vector database unless justified.
- Sentence Transformers: local embeddings; choose a lightweight model and record its version and vector dimension.
- Configurable low-cost LLM: structured extraction and grounded answer generation; no hardcoded credentials.
- Streamlit: lightweight research interface after backend and evaluation are stable.
- pytest + HTTPX: automated tests; isolate test data from the development database.

## Immediate milestone: PDF ingestion
First inspect the repo and propose the implementation; wait for approval before substantial edits.

Implement `POST /papers/upload` accepting multipart fields `file`, `title`, `year`. Keep existing CRUD response formats unchanged. Prefer a small dedicated ingestion module over placing parsing logic entirely in `main.py`.

Requirements:
- Validate title/year consistently with existing schemas; reject empty, oversized, malformed, encrypted or unsupported PDFs with clear client errors. Use a configurable size limit (suggested initial default: 10 MiB), bounded reads, PDF signature checking and actual parser validation. Do not trust filename or MIME alone.
- Extract text with `pypdf`, retaining original 1-based PDF page numbers. Handle empty pages; reject documents with no extractable text and explain that OCR is not supported yet. Avoid claiming perfect extraction of complex layouts.
- Normalize text conservatively and split per page into deterministic overlapping chunks. Suggested initial defaults: 1000 characters with 150 characters overlap; use sensible boundaries where practical. Keep chunk indices consistently 0-based within each page and validate overlap is smaller than chunk size. These are initial choices, not tuned values.
- Save paper and chunks atomically in one SQLAlchemy transaction; flush to obtain the paper ID, commit once, roll back on failure. Do not persist partial uploads.
- Return HTTP 201 and a dedicated response containing paper ID, title, year, total PDF pages and chunk count. Preserve page provenance for later citations.
- Do not store original PDFs by default; document this limitation. Do not silently overwrite existing papers. Duplicate-document detection can be a later milestone; document current behavior.
- Avoid blocking the async event loop with synchronous parsing or database operations; use a synchronous route or appropriate offloading. Close upload resources.
- Add focused unit tests for chunking and extraction plus integration tests for valid upload, invalid PDF, invalid metadata, no extractable text, size limits, rollback and existing CRUD compatibility. Use generated/synthetic fixtures where possible.
- Verify deleting a paper removes its chunks. Do not run destructive tests against the user's existing data.

## Roadmap (implement sequentially)
1. Project setup and Git — reported complete.
2. PostgreSQL and paper CRUD — reported complete.
3. PaperChunk model — reported complete locally; verify Git and schema.
4. PDF ingestion and chunking — next.
5. Neo4j connectivity, constraints and indexes.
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

After automated tests are configured, run `python -m pytest -q` using an isolated test database where applicable. Do not assume pytest is installed yet. Check Git diff and report changed files before suggesting a commit message.

## First session with Codex
Inspect repository files and Git status without modifying anything. Summarize verified progress, discrepancies from this handoff, any blockers and a concrete plan for milestone 4. Wait for developer approval before implementing. Do not restart the project from scratch.
