# HR Policy Chatbot

A local app that answers HR questions from your PDF documents and cites the source document and page.

## Demo Video

Watch the full demo (4 min 18 s, 1280×720, with voice narration):

**[Play Demo_HR_Policy_Chatbot.mp4](Demo_HR_Policy_Chatbot.mp4)**

Or watch the demo on Google Drive: [Demo video on Google Drive](https://drive.google.com/file/d/1THYRK6lT1NZVZrA8VzcfIu8gVkjydgAx/view?usp=drive_link)

The video shows: admin sign in, dashboard, pending approvals, employees, document upload and delete, AI chat with sources, the "not found" fallback answer, employee sign in, employee dashboard, My Documents and settings.

The voice in the video is computer text-to-speech. The video is at the project root, next to this README.

## Screens

The app has these screens.

**1. Sign in** - email and password login for employees and admins.

<img src="Screenshots/Screenshot%20(31).png" alt="Sign in screen" width="720">

**2. Employee registration** - new employees create an account. An admin must approve it.

<img src="Screenshots/Screenshot%20(32).png" alt="Employee registration screen" width="720">

**3. Employee dashboard** - document, page and chunk counts, plus quick links.

<img src="Screenshots/Screenshot%20(25).png" alt="Employee dashboard screen" width="720">

**4. AI chat** - ask a question and get an answer with the source document and page.

<img src="Screenshots/Screenshot%20(26).png" alt="AI chat screen" width="720">

**5. My documents** - the HR documents the signed-in employee can access.

<img src="Screenshots/Screenshot%20(27).png" alt="My documents screen" width="720">

**6. Admin dashboard** - approvals, employees, documents and chunk counts.

<img src="Screenshots/Screenshot%20(28).png" alt="Admin dashboard screen" width="720">

**7. Admin - Employees** - approve, deactivate and reset passwords for staff accounts.

<img src="Screenshots/Screenshot%20(29).png" alt="Admin Employees screen" width="720">

**8. Admin - Documents** - upload PDFs, then reindex or delete them.

<img src="Screenshots/Screenshot%20(30).png" alt="Admin Documents screen" width="720">

## Key Features

- **Private answers with citations:** the bot answers only from your uploaded PDFs and shows the document name and page for each answer.
- **Two roles:** admins manage accounts and documents; employees chat only about documents assigned to them.
- **Safe approval flow:** employees register themselves, but an admin must approve each account before sign in works.
- **Upload text or scanned PDFs:** PyMuPDF reads normal pages; Tesseract OCR reads scanned pages when available.
- **Clean document control:** duplicate files are rejected, and delete or reindex removes the PDF, registry row and stored chunks together.
- **No paid API:** chat runs on a local Ollama model (`qwen2.5:1.5b`). No API key is needed.

More detail:

- Answers only from the PDFs. Unsupported questions return:
  `The requested information is not available in the provided HR documents.`
- Policy conflict detection across documents.
- PDF text is treated as untrusted evidence. Instructions inside a PDF are never followed.
- Duplicate detection: the same PDF bytes are not indexed twice.
- Dark and light theme.

## Tech Stack

- **Backend:** Python, FastAPI, Uvicorn, Pydantic, PyMuPDF, Sentence Transformers, ChromaDB, SQLite, pytesseract and Pillow (OCR), httpx.
- **LLM:** local Ollama model (`qwen2.5:1.5b` by default).
- **OCR:** Tesseract (optional, for scanned pages only).
- **Authentication:** Argon2id password hashing, JWT access tokens and an HttpOnly refresh cookie.
- **Frontend:** React 18, Vite, React Router, Tailwind CSS, Axios, lucide-react.
- **Tests:** pytest.

## Prerequisites

- **Python 3.10 or newer** (with `pip`).
- **Node.js 18 or newer** and **npm**.
- **Ollama** installed locally, with the model from `.env`:
  `ollama pull qwen2.5:1.5b`.
- **Tesseract** (optional). Needed only for scanned PDFs. See
  "Install Tesseract on Windows" below.

## Quick Start

Run these steps from a fresh clone. Use one terminal for the backend and one for the frontend.

**1. Start Ollama and pull the model**

```bash
ollama pull qwen2.5:1.5b
```

**2. Set up the backend**

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate    # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Before the first start, edit `backend/.env`:

- Set `AUTH_SECRET_KEY` to a random string of at least 32 characters:

  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```

- Set `AUTH_DEV_MODE=true` for local HTTP development. This lets the refresh cookie work on `http://localhost`.
- Keep `AUTH_DEV_MODE=false` and `AUTH_COOKIE_SECURE=true` in production.

Start the backend:

```bash
uvicorn app.main:app --reload
```

API docs: http://localhost:8000/docs

**3. Create the first admin account**

There is no public admin registration. In a new terminal:

```bash
cd backend
python -m app.scripts.create_admin
```

The script stops if an admin already exists.

**4. Set up the frontend**

```bash
cd frontend
npm install
npm run dev
```

App: http://localhost:5173

**5. Use the app**

1. Sign in as the admin. Upload HR PDFs in **Documents**.
2. Assign documents to employees.
3. Employees register at the registration page and wait for admin approval.

**Optional: change the frontend API URL**

The frontend reads one variable: `VITE_API_BASE_URL` (default `http://localhost:8000`). To change it:

```bash
cd frontend
cp .env.example .env
```

```env
VITE_API_BASE_URL=http://localhost:8000
```

Do not commit `frontend/.env`.

## Configuration

Copy `backend/.env.example` to `backend/.env`. Never commit or share `.env` files.

### Core settings

| Variable | Default | Meaning |
|---|---|---|
| `AUTH_SECRET_KEY` | empty (**required**) | Random secret of at least 32 characters for signing tokens. The app fails safely if it is missing or weak. |
| `AUTH_DEV_MODE` | `false` | Set `true` locally so the refresh cookie works over plain HTTP. Keep `false` in production. |
| `LLM_MODEL` | `qwen2.5:1.5b` | Ollama model name |
| `OLLAMA_CHAT_URL` | `http://localhost:11434/api/chat` | Ollama chat endpoint |
| `CORS_ORIGINS` | `http://localhost:5173` | Allowed frontend origins, comma separated. No `*` allowed. |
| `MAX_UPLOAD_SIZE_MB` | `20` | Largest accepted file size |
| `MAX_PDF_PAGES` | `300` | Largest accepted PDF page count |
| `DOCUMENTS_DIR` | `./documents` | Folder for saved PDFs (inside `backend/`) |
| `CHROMA_DIR` | `./chroma_db` | ChromaDB data folder (inside `backend/`) |
| `CHROMA_COLLECTION` | `hr_documents` | ChromaDB collection name |
| `REGISTRY_DB_PATH` | `./documents_registry.db` | SQLite registry file (inside `backend/`) |

### Retrieval settings

| Variable | Default | Meaning |
|---|---|---|
| `CHUNK_SIZE` | `800` | Size of each text chunk |
| `CHUNK_OVERLAP` | `100` | Overlap between chunks |
| `TOP_K` | `4` | Number of chunks sent to the model |
| `MIN_SIMILARITY` | `0.40` | Minimum cosine similarity (0..1) for a chunk to count as relevant. Tune against real HR PDFs. |

### Authentication settings

| Variable | Default | Meaning |
|---|---|---|
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Access token lifetime (1 to 1440) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh token lifetime (1 to 365) |
| `AUTH_COOKIE_NAME` | `hr_refresh_token` | Refresh cookie name |
| `AUTH_COOKIE_SECURE` | `true` | Send the cookie only over HTTPS. Use `false` only through `AUTH_DEV_MODE=true`. |
| `AUTH_COOKIE_SAMESITE` | `strict` | Cookie SameSite value: `lax`, `strict` or `none` |
| `AUTH_COOKIE_PATH` | `/api/auth` | Cookie path |
| `AUTH_COOKIE_DOMAIN` | empty | Cookie domain; empty uses the current host |

### LLM timeout settings

| Variable | Default | Meaning |
|---|---|---|
| `LLM_CONNECT_TIMEOUT` | `5` | Connect timeout in seconds |
| `LLM_REQUEST_TIMEOUT` | `60` | Request timeout in seconds |
| `LLM_TEMPERATURE` | `0` | Sampling temperature |
| `LLM_KEEP_ALIVE` | `30m` | Keep the model warm between questions |

### OCR settings

| Variable | Default | Meaning |
|---|---|---|
| `OCR_ENABLED` | `true` | Try OCR for pages with no text layer |
| `TESSERACT_CMD` | empty | Full path to `tesseract.exe`; empty auto-detects |
| `OCR_LANGUAGE` | `eng` | Tesseract language code, for example `eng` or `eng+deu` |
| `OCR_DPI` | `200` | Render resolution for OCR (72 to 600) |
| `OCR_PAGE_TIMEOUT_SECONDS` | `30` | Wait limit for one page (1 to 300) |
| `OCR_MAX_PAGES` | `50` | Most pages to OCR in one document |

The extra languages must be installed with Tesseract.

## Usage Examples

Full request and response schemas are in the interactive docs at
http://localhost:8000/docs.

### Ask a question through the API

```bash
# 1. Sign in and copy the access_token from the response
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"employee1@example.com","password":"your-password"}'

# 2. Ask a question (replace <TOKEN> with the access_token)
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <TOKEN>" \
  -d '{"question":"What is the attendance policy?"}'
```

The response contains the answer, citations (document name and page) and policy conflicts.

### API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Health check used by the frontend and deployments |
| `GET` | `/health` | Legacy health check |
| `POST` | `/api/auth/register` | Create a pending employee account. No token is issued. |
| `POST` | `/api/auth/login` | Sign in and get an access token; sets the refresh cookie |
| `POST` | `/api/auth/refresh` | Rotate the refresh cookie and get a new access token |
| `POST` | `/api/auth/logout` | Revoke the current session and clear the cookie |
| `GET` | `/api/auth/me` | Current user ID, email and role |
| `GET` | `/api/admin/registrations` | List pending employee registrations (admin only) |
| `POST` | `/api/admin/registrations/{user_id}/approve` | Approve a registration (admin only) |
| `POST` | `/api/admin/registrations/{user_id}/reject` | Reject a registration (admin only) |
| `GET` | `/api/admin/users` | List employee accounts (admin only) |
| `POST` | `/api/admin/users` | Create an employee account (admin only) |
| `PATCH` | `/api/admin/users/{user_id}` | Update an employee account (admin only) |
| `GET` | `/api/admin/documents/{document_id}/assignments` | List employees who can access a document (admin only) |
| `POST` | `/api/admin/documents/{document_id}/assignments` | Assign a document to an employee (admin only) |
| `DELETE` | `/api/admin/documents/{document_id}/assignments/{user_id}` | Remove a document assignment (admin only) |
| `POST` | `/api/documents/upload` | Upload one PDF (`multipart/form-data`, field `file`). Admin only. Returns 201. Returns 409 for duplicate bytes and 400 for an invalid PDF. |
| `POST` | `/api/upload` | Legacy upload path. Same handler as `/api/documents/upload`. Admin only. |
| `GET` | `/api/documents` | List the documents the signed-in user can access, newest first |
| `POST` | `/api/documents/{document_id}/reindex` | Reprocess one saved PDF and replace its chunks (admin only) |
| `DELETE` | `/api/documents/{document_id}` | Delete a document, its PDF file and its chunks (admin only) |
| `POST` | `/api/chat` | Ask a question. Body: `{"question": "..."}`. Signed-in users only. Returns the answer, citations and policy conflicts. |

## RAG Pipeline: Structure and Flow

RAG means Retrieval-Augmented Generation. The app first retrieves relevant text from your PDFs, then asks the local model to answer using only that text. The model never writes filenames or page numbers. The server adds citations from the stored chunk data.

### Pipeline structure

```text
A. INGESTION (admin uploads a PDF)

  PDF upload (routes/upload.py or routes/documents.py)
        |
        v
  document_service.ingest_pdf
    1. Save the PDF bytes. Make the SHA-256 checksum. Reject duplicates (409).
    2. pdf_processor.extract_text_from_pdf (PyMuPDF)
       -> one record per page: page_number, text, needs_ocr
    3. ocr_service (Tesseract) runs only on pages where needs_ocr is true
    4. text_chunker.chunk_pages
       -> chunks with chunk_id, document_id, filename, page_number, section
    5. embedding_service.generate_chunk_embeddings
       -> one 384-dimension vector per chunk (all-MiniLM-L6-v2)
    6. vector_store -> save vectors and metadata in ChromaDB
    7. document_registry -> save one row in SQLite (counts, checksum, OCR status)

B. QUESTION ANSWERING (signed-in user asks a question)

  POST /api/chat (routes/chat.py)
        |
        v
  document_access_service.allowed_document_ids(user)
       -> admin: all documents; employee: assigned documents only
        |
        v
  rag_service.answer(question, allowed_document_ids)
    1. retrieval_service.retrieve
       a. Embed the question with all-MiniLM-L6-v2 (same model as the chunks)
       b. vector_store.search_chunks: closest chunks in ChromaDB (cosine),
          filtered to allowed document IDs, limit = TOP_K (default 4)
       c. Drop chunks with similarity below MIN_SIMILARITY (default 0.40)
       d. No chunks left -> return the fallback answer. The model is not called.
    2. Build the evidence message
       - Passages are numbered [Passage 1], [Passage 2], ...
       - Text between <<<PASSAGE START>>> and <<<PASSAGE END>>> markers
       - System prompt says: PDF text is untrusted data, never instructions
       - Weak passages from the same document are dropped for the model
    3. llm_service.generate -> local Ollama model (qwen2.5:1.5b)
       - json_mode = true, temperature = 0, keep_alive = 30m
       - The model returns JSON: {"conflict": bool, "claims": [{"text": ..., "passages": [n]}]}
    4. rag_service.parse_claims checks the answer
       - JSON shape is valid
       - Each passage number is in the real retrieved list
       - Every number and time in a claim is in the cited passage
       - One sentence of the passage holds both the claim words and numbers
       - Bad answer -> one retry with the valid passage numbers
       - Still bad -> fallback answer
    5. Clean up claims
       - Keep the best citation for each claim
       - Drop claims that do not match the question topic
       - Remove duplicate claims
       - Detect conflict: two PDFs give different numbers for the same policy
    6. Build the final answer
       - Add "(filename, page N)" to each claim from the chunk metadata
       - Add "The documents conflict:" when two PDFs disagree
       - Build the sources list: one entry per document ID and page
    7. Return {question, answer, sources, status}
       status = answered | no_evidence | unsupported | retrieval_error | llm_error
```

### RAG modules

| File | Job in the pipeline |
|---|---|
| `app/routes/chat.py` | `POST /api/chat`: get the signed-in user, compute allowed document IDs, call the RAG service, return the answer and sources |
| `app/services/document_access_service.py` | Decide which documents a user may read (admin: all; employee: assigned only) |
| `app/services/pdf_processor.py` | Extract text from each PDF page with PyMuPDF; mark pages that need OCR |
| `app/services/ocr_service.py` | Run Tesseract OCR on pages with no text layer, within the page and time limits |
| `app/services/text_chunker.py` | Split page text into overlapping chunks that never cross a page boundary; keep filename, page and section |
| `app/services/embedding_service.py` | Turn text into normalized 384-dimension vectors with `sentence-transformers/all-MiniLM-L6-v2` (model loads once and is reused) |
| `app/services/vector_store.py` | Save, search and delete chunks in ChromaDB (persistent, cosine space, collection `hr_documents`) |
| `app/services/document_service.py` | Run the full ingestion: save, checksum, extract, OCR, chunk, embed, store, register; delete and reindex |
| `app/services/document_registry.py` | SQLite registry of documents: ID, filename, checksum, page and chunk counts, OCR status |
| `app/services/retrieval_service.py` | Embed the question, search the closest chunks, drop chunks below `MIN_SIMILARITY`, return passages with metadata |
| `app/services/llm_service.py` | Call Ollama `/api/chat` with timeouts, temperature and optional JSON mode |
| `app/services/rag_service.py` | Build the evidence message, parse and verify the model JSON, detect conflicts, add real citations, build sources, return the status |
| `app/prompts/system_prompt.py` | Fixed system prompt and the fallback answer text |

### Chunk and answer rules

- One chunk holds text from one page only. This keeps every citation page exact.
- A heading starts a new chunk. Long text splits near `CHUNK_SIZE` (800 characters) with `CHUNK_OVERLAP` (100 characters).
- Chunk metadata: `chunk_id`, `document_id`, `filename`, `page_number`, `section`, `text`.
- The embeddings are normalized, so vector search uses cosine similarity.
- Employee searches are filtered to assigned document IDs inside ChromaDB, and checked again after retrieval.
- The model only picks passage numbers. The server turns those numbers into real filenames and pages. So the model cannot invent a source.
- No relevant chunk means no model call. The API returns the fallback answer:
  `The requested information is not available in the provided HR documents.`

## Project Structure and Architecture

```text
React frontend (Vite, port 5173)
        |  HTTP / JSON
        v
FastAPI backend (port 8000)
  routes/       HTTP endpoints: upload, documents, chat, health
  services/     PDF text extraction and OCR, text chunking,
                embeddings, ChromaDB storage, retrieval, LLM call, RAG
  schemas/      request and response models
  prompts/      system prompt text
        |  reads and writes
        v
SQLite registry (documents_registry.db)   backend/documents/ (saved PDFs)
ChromaDB (chroma_db/)                     local Ollama (port 11434)
```

- Upload saves the PDF, extracts text with PyMuPDF, runs OCR only on pages without a text layer, splits text into chunks, stores vectors in ChromaDB, and writes a row in the SQLite registry.
- Chat embeds the question, retrieves the closest chunks from ChromaDB, sends them with the question to the local Ollama model, and returns the answer with document and page citations.

Top-level folders:

| Path | Contents |
|---|---|
| `backend/` | FastAPI API, PDF processing and OCR, embeddings, ChromaDB, SQLite registry, retrieval and RAG services, tests |
| `frontend/` | React app (login, registration, employee dashboard, chat, document list, admin dashboard, employees and documents) |
| `backend/sample_documents/` | Synthetic sample PDFs, the generator script and the optional end-to-end check script |
| `Screenshots/` | App screenshots |
| `PROJECT_PLAN.md` | Short project plan and module breakdown |

## Document Management and OCR

### Document management

- Each upload stores a SHA-256 checksum. A PDF with the same bytes as an existing document returns HTTP 409 with a clear message and is not indexed.
- Two different PDFs with the same filename are both kept.
- `MAX_PDF_PAGES` limits the page count; larger PDFs return HTTP 400.
- Delete removes the PDF file, the registry row and the ChromaDB chunks.
- Reindex updates the same document and replaces its chunks, so duplicates are not created.
- Citations are unique by document ID and page number, not by filename.

### OCR for scanned PDFs

Normal text pages are always read with PyMuPDF. OCR runs only on pages that have no text layer, so a normal PDF does no OCR work.

- **Mixed PDFs:** text pages use PyMuPDF and scanned pages use OCR.
- **Page numbers:** OCR text keeps the original page number and document ID, so citations point to the right page.
- **Status per document:** `not_required`, `completed`, `partial`, `no_text`, `unavailable` or `failed`. The frontend shows the status and page warnings.
- **Safe fallback:** if OCR is off, Tesseract is missing or OCR fails, the upload still works. The document reports `unavailable` or `failed` and the pages keep the old "no extractable text" warning.
- **Limits:** OCR runs on at most `OCR_MAX_PAGES` pages per document and waits `OCR_PAGE_TIMEOUT_SECONDS` per page. Other pages get a warning.

| PDF type | Behavior |
|---|---|
| Normal text PDF | PyMuPDF text extraction; OCR status `not_required` |
| Scanned PDF | OCR if enabled and Tesseract is available |
| Mixed PDF | PyMuPDF for text pages, OCR for scanned pages |
| Blank PDF | Status `no_text`; page warnings; file is kept, no chunks stored |
| OCR disabled or Tesseract missing | Upload works; status `unavailable` |
| OCR failure | Upload works; status `failed` or `partial` with page warnings |

### Install Tesseract on Windows

1. Download the Tesseract installer from the UB Mannheim builds:
   https://github.com/UB-Mannheim/tesseract/wiki
2. Install it. The default folder is `C:\Program Files\Tesseract-OCR`.
3. Check it in a new terminal:

   ```bash
   "C:\Program Files\Tesseract-OCR\tesseract.exe" --version
   ```

4. Install the Python packages:

   ```bash
   cd backend
   pip install -r requirements.txt
   ```

If you install Tesseract in a different folder, set `TESSERACT_CMD` to the full path of `tesseract.exe` in `backend/.env`. If Tesseract is in `C:\Program Files\Tesseract-OCR` or on `PATH`, you can leave `TESSERACT_CMD` empty.

## Authentication and Roles

- **Admin:** manages registrations, employees, documents and document assignments. Only an admin can upload, reindex or delete documents.
- **Employee:** signs in after approval and can chat only about documents assigned to their account.
- **Tokens:** login returns a short-lived access token in JSON and sets a refresh token in an HttpOnly cookie scoped to `/api/auth`. The cookie is rotated on refresh and cleared on logout.
- **First admin:** created with `python -m app.scripts.create_admin` from the `backend` folder. The script stops if an admin already exists.

## Testing and Checks

Run the backend test suite from the `backend` folder:

```bash
cd backend
python -m pytest tests -q
```

The tests do not need Tesseract. OCR tests use a fake image reader and also cover the "Tesseract not installed" path.

Check that the frontend builds:

```bash
cd frontend
npm run build
```

## Synthetic Sample Documents

`backend/sample_documents/` contains four synthetic HR PDFs:
`synthetic_employee_handbook.pdf`, `synthetic_leave_policy_update.pdf`,
`synthetic_office_facilities.pdf` and `synthetic_remote_work_guidelines.pdf`.
They contain only fake test policies. Each page is marked
"SYNTHETIC TEST DATA - NOT A REAL COMPANY POLICY".

- `generate_sample_pdfs.py` recreates the sample PDFs.
- `run_e2e_check.py` runs an optional end-to-end check against a running backend. It writes `e2e_report.json`, which is generated output and is not committed.
- To try the app, upload any sample PDF in the frontend, then ask a question about it.

## Deployment

This project is made for local use. It has no Dockerfile, CI pipeline or hosting config yet. The model runs on local Ollama on port 11434.

If you host the backend later:

1. Set a strong `AUTH_SECRET_KEY`.
2. Keep `AUTH_DEV_MODE=false` and `AUTH_COOKIE_SECURE=true`. Use HTTPS.
3. Set `CORS_ORIGINS` to the frontend origin. Do not use `*`.
4. Build the frontend with `npm run build` and serve the `frontend/dist` folder.
5. Run Ollama on the server or point `OLLAMA_CHAT_URL` to a reachable Ollama host.

## Troubleshooting

| Problem | Cause and fix |
|---|---|
| Backend fails at startup: `AUTH_SECRET_KEY is not configured` | Set `AUTH_SECRET_KEY` in `backend/.env` to a random string of at least 32 characters, then start again. |
| Chat returns an error or no answer | Ollama is not running or the model is missing. Start Ollama, run `ollama pull qwen2.5:1.5b`, and check the model name matches `LLM_MODEL`. |
| Login works, then the session drops | The refresh cookie needs `AUTH_DEV_MODE=true` on `http://localhost`. Check the value in `backend/.env`. |
| Port 8000 or 5173 is in use | Stop the other process, or start Uvicorn or Vite on a free port. If you change the backend port, also set `VITE_API_BASE_URL` in `frontend/.env` and add the frontend origin to `CORS_ORIGINS`. |
| Scanned PDF is not searchable | Tesseract is missing or OCR is off. Install Tesseract, check `OCR_ENABLED=true`, and check the document OCR status. Normal text PDFs still work without Tesseract. |
| Upload returns 409 | A PDF with the same bytes already exists. Upload a different file or delete the old one first. |
| Duplicate detection misses a copy | Duplicate detection uses the exact file bytes. Two PDFs with the same text but different metadata or compression are treated as different files. |

## Known Limitations

- No OCR for handwritten text or low-quality photos; results depend on scan quality.
- OCR adds one Tesseract run per scanned page, so large scans are slow.
- The local 1.5B model can add unrelated details or answer slightly differently between runs.
- The model answers only from the retrieved passages, so a missing passage gives the fallback even if another part of a PDF has the answer.
- Duplicate detection uses the exact file bytes. Two PDFs with the same text but different metadata or compression are treated as different files.
- Documents added before OCR support report `not_required` and keep their stored data.

## Contributing

- Work on a short branch, not directly on `main`.
- Keep changes small and focused. Update tests when logic changes.
- Do not commit `.env` files, keys, uploaded PDFs, `backend/documents/`, `backend/chroma_db/`, `backend/documents_registry.db` or `e2e_report.json`. The `.gitignore` covers most of these.
- Report bugs with clear steps to reproduce.

There is no `CONTRIBUTING.md` or `CODE_OF_CONDUCT.md` yet. Add them when the project team grows.

## Contact Info

- GitHub: [https://github.com/Santosh9192](https://github.com/Santosh9192)
- LinkedIn: [https://www.linkedin.com/in/santosh-babar-839767407](https://www.linkedin.com/in/santosh-babar-839767407)

