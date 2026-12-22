# GraphScholar

GraphScholar stores research paper metadata and page-aware text chunks in PostgreSQL. The FastAPI backend supports paper CRUD and PDF ingestion.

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
