# GraphScholar

GraphScholar is a local research assistant for PDFs. Search with vectors, keywords and graph connections, then inspect the exact passages selected by a local language model. PostgreSQL owns the paper records and text. Neo4j stores the derived graph and search indexes.

## Run the research assistant

Use Python 3.11, a running PostgreSQL database, and a local Neo4j instance with schema privileges. For a fresh checkout create a virtual environment, install dependencies, and populate an ignored `.env` using the keys in `.env.example`. Keep existing credentials in place. Run the following from the repository root, using the virtual environment in every terminal.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -c "from backend.database import engine; from backend.models import Base; Base.metadata.create_all(engine)"
python -m backend.graph_schema
python -m backend.embeddings
```

The table creation command bootstraps a fresh database. Existing schema changes require separate migration planning. The embedding command downloads checksum-verified ONNX and tokenizer files to the GraphScholar directory under LOCALAPPDATA on Windows or the home directory elsewhere. Override the directory with `GS_MODELS` in the shell.

Open three terminals for the local model, API, and interface respectively.

```powershell
.\start-model.ps1
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
python -m streamlit run frontend.py --server.address 127.0.0.1 --server.headless true
```

The Windows script downloads the CPU build of llama.cpp b6500 and Qwen2.5-0.5B-Instruct Q4_K_M on first use. For an existing local Ollama server set `GS_LLM_URL=http://127.0.0.1:11434/v1/chat/completions` and `GS_LLM_MODEL` to an installed model that supports structured JSON. Restart FastAPI after configuration changes. Search works independently of the language model.

1. Open [GraphScholar](http://127.0.0.1:8501). Upload a selectable-text PDF and save the metadata.
2. Select the paper and click **Index paper**. Retry this step after an interrupted index job. Saving the PDF again creates another paper.
3. Search across the indexed library. Switch between vector, hybrid and graph modes. **Ask with citations** selects verbatim evidence and shows the PDF page, chunk ID and original passage.
4. Use [Swagger](http://127.0.0.1:8000/docs) for `POST /papers/{paper_id}/index`, `POST /search` and `POST /ask`. Example question body:

```json
{"question":"Which data collection instrument was used?", "mode":"graph", "limit":5}
```

## Indexing and answer design

- `python -m backend.indexing --paper-id 7` runs the same indexing operation as the UI. One Neo4j transaction upserts chunks and candidate evidence. Reindex after metadata changes and after adding cited papers. A failed graph transaction can be retried from PostgreSQL.
- The extractor uses byline rules, repeated phrases, method cues, finding sentences and title matches in references. USES, REPORTS and CITES record the source chunk ID. These are heuristic candidates. A cited title must match an already indexed paper. References split across chunks, namesakes, and contradictory claims require review.
- The 384-dimensional MiniLM encoder uses the pinned revision in `backend/embeddings.py`, 256-token truncation, attention-mask mean pooling and L2 normalization. Batches contain up to eight inputs. A content hash and model identifier allow reuse of cached vectors.
- Vector search uses cosine similarity. Hybrid search combines vector and full-text ranks with reciprocal rank fusion. Graph mode adds a weighted two-hop expansion through shared concepts from up to five seeds, 20 topics and 30 neighbors per topic. The older Neo4j query procedures used for 5.26 compatibility issue deprecation notices on newer releases.
- Search checks chunk hashes against PostgreSQL and discards stale or deleted hits. Stale nodes can still occupy search slots. Graph cleanup and synchronization are manual. Concurrent edits may require reindexing.
- The local model selects numbered sentences from bounded evidence. Python checks IDs, reconstructs exact text with normalized whitespace, and attaches chunk citations. Missing evidence or invalid output returns an explicit status. A valid citation proves text provenance, not relevance. Check the passages for disagreements. This is an extractive assistant and does not automatically reconcile contradictory studies.

## Optional containers

Use Docker Compose on a machine with sufficient disk and memory. Create a separate ignored `.env.compose` containing fresh `DB_PASSWORD` and `NEO4J_PASSWORD` values. Run `docker compose --env-file .env.compose up --build` with native ports 8000 and 8501 free. The stack initializes independent database volumes. For answers place the same Qwen GGUF at `models/qwen.gguf` and add `--profile answers` before `up`. The model container shares the API network namespace. Bindings are local. Keep this unauthenticated development stack private.

## Evaluation pilot

Run `python -m backend.evaluate --answers` on the original development corpus (paper 7, EJ1172284, chunks 1–53). Omit `--answers` for retrieval only. For other corpora adapt the relevance labels and corpus guard in `backend/evaluate.py`. The PDF and model weights are excluded from Git.

Five development questions used manually selected supporting chunk IDs. Recall@5 averages the fraction of labeled chunks found per question. Search latency is a warm local mean excluding answer generation. Citation precision counts emitted citations matching those labels. The final column requires both an expected keyword and at least one labeled citation. This proxy cannot assess complete scientific correctness.

| Mode | Recall@5 | Search ms | Citation precision | Keyword + source |
| --- | ---: | ---: | ---: | ---: |
| Vector | 0.200 | 43.1 | 1/10 | 1/5 |
| Hybrid | 0.467 | 56.1 | 2/10 | 2/5 |
| Graph | 0.667 | 270.1 | 2/11 | 1/5 |

This run used local CPU inference and incurred no paid API calls. Hardware and electricity costs were unmeasured. Results are specific to one paper and sparse labels. The questions informed development. A later sentence-ranking experiment reduced hybrid keyword-plus-source hits to zero and was reverted. Use a larger held-out corpus and human grading before drawing conclusions about graph retrieval or answer reliability.

## PDF ingestion

`POST /papers/upload` accepts multipart fields `file`, `title`, and `year`. Use a title of 1–255 characters containing visible text and a year from 1 through 2100. A successful upload returns HTTP 201 with `id`, `title`, `year`, `total_pages`, and `chunk_count`.

The server checks the file signature, parses the PDF with pypdf, and extracts text page by page. Blank pages count toward `total_pages` and produce no chunks. Chunk positions use 1-based PDF page numbers and 0-based indices within each page. Each upload saves the paper and all chunks in one PostgreSQL transaction. The database stores extracted text and metadata only. Repeated uploads create separate papers.

Empty, invalid, encrypted, unsupported, or textless PDFs return HTTP 422. Exceeding a file, page, or extracted text limit returns HTTP 413. Extraction supports PDFs with embedded text. Image-only scans require OCR, and reading order in tables and multi-column layouts can vary.

| Environment variable | Default |
| --- | ---: |
| `PDF_MAX_UPLOAD_BYTES` | 10485760 (10 MiB) |
| `PDF_MAX_PAGES` | 200 |
| `PDF_MAX_TEXT_CHARS` | 1000000 |
| `PDF_CHUNK_SIZE` | 1000 characters |
| `PDF_CHUNK_OVERLAP` | 150 characters |

Values are read at application startup. Limits and chunk size must be positive. Overlap must be nonnegative and smaller than the chunk size. The file read limit applies after FastAPI parses the multipart body. Enforce a separate request-body size limit at the ingress or reverse proxy before exposing the endpoint to untrusted traffic. Page count is checked before text extraction and the text budget is checked after extracting each page. These checks cannot bound parser CPU time or peak memory during a single parse or decompression. Process isolation and execution budgets are potential improvements for public uploads.

### Troubleshooting a failed save

Upload persistence errors log the failing stage, exception type, PostgreSQL SQLSTATE, and known constraint name. The HTTP response remains generic. A `23505` on `papers_pkey` or `paper_chunks_pkey` can indicate that a generated ID collided with an existing row. After a restore or import that sets IDs explicitly, verify the next value of each owned sequence against its table's IDs. If a sequence needs repair, have the database operator realign it under controlled write access before resuming uploads.

## Try it in Swagger

Run these commands from the repository root with your existing PostgreSQL configuration and the `papers` and `paper_chunks` tables in place.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

1. Open Swagger at `http://127.0.0.1:8000/docs`.
2. Expand **POST /papers/upload** and select **Try it out**.
3. Choose a small PDF with selectable text under **file**. Enter `Swagger PDF test` for **title** and `2024` for **year**.
4. Select **Execute**. Expect HTTP 201 and record the returned `id`. Check that `total_pages` matches the PDF and `chunk_count` is positive.
5. Run **GET /papers/{paper_id}** using that ID. Expect HTTP 200 with the paper's ID, title, and year. The successful upload creates a record in the database used by this server.
6. Retry the upload with a plain-text file or year `0`. Expect HTTP 422.

## Local Neo4j setup

Install the runtime requirements and start Neo4j Desktop. Configure `NEO4J_URI` (for example `bolt://localhost:7687`), `NEO4J_USERNAME`, `NEO4J_PASSWORD`, and `NEO4J_DATABASE` in your local environment or ignored `.env`. Use the database name inside the instance, typically `neo4j`.

```powershell
.\.venv\Scripts\python.exe -m backend.graph_database
.\.venv\Scripts\python.exe -m backend.graph_schema
```

The first command verifies connectivity and runs a query against the selected database. The second creates uniqueness constraints on `Paper.paper_id` and `Chunk.chunk_id` and a range index on `Chunk.paper_id` for finding chunks by paper. Each statement commits separately. Rerun the command after resolving any conflicting schema or duplicate IDs. The API continues to use PostgreSQL independently. Use the manual sync command below to populate Neo4j.

## Sync one paper

After schema setup, find the numeric ID through `GET /papers` and substitute it for 7 below.

```powershell
.\.venv\Scripts\python.exe -m backend.graph_sync --paper-id 7
```

The command reads one PostgreSQL snapshot and upserts the paper, its chunks and their HAS_CHUNK links in one Neo4j transaction. Rerun after a failure or metadata change. PostgreSQL stays authoritative. This manual command does not propagate deletions or remove stale graph records.

## Preview author candidates

Run `python -m backend.author_extraction --paper-id 7` with an existing PostgreSQL paper ID. The command reads PDF page 1, chunk index 0 and prints candidate names with the source chunk ID. It requires a matching title followed by a name block and an affiliation marker or abstract heading. Review candidates against the PDF before using them. A split byline, multiple affiliation blocks, or unusual name formatting can cause missing or incorrect candidates. This preview uses local rules and writes nothing to either database.

### Save author candidates to Neo4j

Run `python -m backend.graph_schema` to add the unique Author ID constraint. Sync the paper first, review its preview, then run `python -m backend.author_extraction --paper-id 7 --sync`. The graph title and first chunk must match PostgreSQL. Each AUTHORED_BY link stores candidate status, extraction method, source chunk ID, PDF page, chunk index and 1-based author position.

Author IDs combine paper ID and normalized name. Repeated runs reuse the same links. Identical names within one byline collapse into one candidate, while identities across papers remain separate pending disambiguation. Review stale links manually if the byline changes. Downstream queries should distinguish candidates from verified authors.

## Preview concept candidates

Run `python -m backend.concept_extraction --paper-id 7 --limit 10` to rank two- and three-word phrases by distinct PDF pages. The limit accepts 1–50. Each result includes one supporting PostgreSQL chunk ID per page. The preview ignores English stop words and suppresses identical opening lines on at least three pages and a majority of pages. It reads PostgreSQL without writing to either database.

Phrases must occur on two or more pages. Single-page documents produce no candidates. Repeated phrases can come from references or boilerplate. Review their evidence before treating them as concepts.

### Save concept candidates

Run `python -m backend.graph_schema` and sync the paper first. After reviewing the preview, run `python -m backend.concept_extraction --paper-id 7 --limit 10 --sync`. Each selected page contributes one supporting Chunk-to-Concept MENTIONS link. The relationship records candidate status and extraction method. Matching normalized phrases share one Concept across papers. Synonyms remain separate.

All batches share one Neo4j transaction. If a supporting chunk is missing or differs from PostgreSQL, refresh the paper with `backend.graph_sync` and retry. Sync is additive. Lowering the limit or changing the extractor leaves earlier mentions in place.

## Run tests

Neo4j integration tests require a dedicated local database named `graphscholar-test` on the configured instance. On the local Enterprise instance, create it once using ``CREATE DATABASE `graphscholar-test` IF NOT EXISTS WAIT`` in the system database. The test user needs schema privileges and visibility of both databases. Tests leave the schema in place and roll back synthetic node writes. Without the explicit test database setting the integration test skips.

```powershell
$env:GRAPHSCHOLAR_NEO4J_TEST_DATABASE = 'graphscholar-test'
.\.venv\Scripts\python.exe -m pytest -q tests/test_graph_database.py tests/test_graph_schema.py
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q tests/test_ingestion.py
```

For integration tests, provision a dedicated PostgreSQL database whose name begins with `graphscholar_test_`. The test role needs permission to create schemas there. Set the URL in the current PowerShell session using your test credentials. The development connection must be reachable for a read-only identity check. Missing or unsafe test configuration fails the integration suite before schema setup.

```powershell
$env:GRAPHSCHOLAR_TEST_DATABASE_URL = 'postgresql+psycopg://TEST_USER:TEST_PASSWORD@127.0.0.1:5432/graphscholar_test_ingestion'
.\.venv\Scripts\python.exe -m pytest -q
Remove-Item Env:GRAPHSCHOLAR_TEST_DATABASE_URL
```

Each integration test creates a temporary schema inside a transaction on the test database and overrides FastAPI's database dependency. API commits release savepoints inside that transaction. Test cleanup rolls back the outer transaction, including the schema and its rows.
