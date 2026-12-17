# HR PDF Chatbot

![HR Policy Assistant screens collage](Screenshots/collage.png)

## Screens in the collage

1. **Sign in** - email and password login for employees and admins.
2. **Employee registration** - new employees create an account; an admin must approve it.
3. **Employee dashboard** - document, page and chunk counts, plus quick links.
4. **AI chat** - ask a question and get an answer with the source document and page.
5. **My documents** - the HR documents the signed-in employee can access.
6. **Admin dashboard** - approvals, employees, documents and chunk counts.
7. **Admin - Employees** - approve, deactivate and reset passwords for staff accounts.
8. **Admin - Documents** - upload PDFs, then reindex or delete them.

## Overview

A local RAG application that answers HR questions from uploaded PDF documents.
Answers cite the document name and page. The backend uses FastAPI, PyMuPDF,
Sentence Transformers, ChromaDB, SQLite and a local Ollama model
(`qwen2.5:1.5b`). The frontend is React, Vite, Tailwind CSS and Axios.

## Technology Stack

- **Backend:** Python, FastAPI, Uvicorn, Pydantic, PyMuPDF, Sentence Transformers, ChromaDB, SQLite, pytesseract and Pillow (OCR), httpx.
- **LLM:** local Ollama model (`qwen2.5:1.5b` by default). No paid API or API key is needed.
- **OCR:** Tesseract (optional, for scanned pages only).
- **Authentication:** Argon2id password hashing, JWT access tokens and an HttpOnly refresh cookie.
- **Frontend:** React 18, Vite, React Router, Tailwind CSS, Axios, lucide-react.
- **Tests:** pytest.

## System Architecture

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

- Upload saves the PDF, extracts text with PyMuPDF, runs OCR only on pages
  without a text layer, splits text into chunks, stores vectors in ChromaDB,
  and writes a row in the SQLite registry.
- Chat embeds the question, retrieves the closest chunks from ChromaDB,
  sends them with the question to the local Ollama model, and returns the
  answer with document and page citations.
- See `PROJECT_PLAN.md` for the original module breakdown and project steps.

## Prerequisites

- **Python 3.10 or newer** (with `pip`).
- **Node.js 18 or newer** and **npm**.
- **Ollama** installed locally, with the model from `.env`:
  `ollama pull qwen2.5:1.5b`.
- **Tesseract** (optional). Needed only for scanned PDFs. See
  "Install Tesseract on Windows" below.

## Features

- Employee portal with sign in and self-registration. An admin must approve
  each new employee before sign in works.
- Admin workspace: approve or reject registrations, add employees, deactivate
  accounts, reset passwords and assign documents to employees.
- Employees see and ask about only the documents assigned to them.
- Dark and light theme.
- Upload PDFs (text-based and scanned) with progress and clear errors.
- Duplicate detection: the same PDF bytes are not indexed twice.
- Delete and reindex documents; chunks and files are cleaned together.
- OCR for scanned pages with Tesseract (optional, see below).
- Semantic retrieval from ChromaDB with page-level citations.
- Policy conflict detection across documents.
- Answers only from the PDFs. Unsupported questions return:
  `The requested information is not available in the provided HR documents.`
- PDF text is treated as untrusted evidence. Instructions inside a PDF are
  never followed.

## Structure

- `backend/` - FastAPI API, PDF processing and OCR, embeddings, ChromaDB,
  SQLite registry, retrieval and RAG services, tests.
- `frontend/` - React app (login, registration, employee dashboard, chat,
  document list, admin dashboard, employees and documents).
- `backend/sample_documents/` - synthetic sample PDFs, the generator script,
  and the optional end-to-end check script.
- `PROJECT_PLAN.md` - short project plan and module breakdown.

## OCR for scanned PDFs (Feature overview)

Normal text pages are always read with PyMuPDF. OCR runs only on pages that
have no text layer, so a normal PDF does no OCR work.

- **Mixed PDFs:** text pages use PyMuPDF and scanned pages use OCR.
- **Page numbers:** OCR text keeps the original page number and document ID,
  so citations point to the right page.
- **Status per document:** `not_required`, `completed`, `partial`, `no_text`,
  `unavailable` or `failed`. The frontend shows the status and page warnings.
- **Safe fallback:** if OCR is off, Tesseract is missing or OCR fails, the
  upload still works. The document reports `unavailable` or `failed` and the
  pages keep the old "no extractable text" warning.
- **Limits:** OCR runs on at most `OCR_MAX_PAGES` pages per document and waits
  `OCR_PAGE_TIMEOUT_SECONDS` per page. Other pages get a warning.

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

If you install Tesseract in a different folder, set `TESSERACT_CMD` to the full
path of `tesseract.exe` in `backend/.env`. If Tesseract is in
`C:\Program Files\Tesseract-OCR` or on `PATH`, you can leave `TESSERACT_CMD`
empty.

### OCR settings in `backend/.env`

Copy `backend/.env.example` to `backend/.env`. Do not share your `.env` file.

| Variable | Default | Meaning |
|---|---|---|
| `OCR_ENABLED` | `true` | Try OCR for pages with no text layer |
| `TESSERACT_CMD` | empty | Full path to `tesseract.exe`; empty auto-detects |
| `OCR_LANGUAGE` | `eng` | Tesseract language code, for example `eng` or `eng+deu` |
| `OCR_DPI` | `200` | Render resolution for OCR (72 to 600) |
| `OCR_PAGE_TIMEOUT_SECONDS` | `30` | Wait limit for one page (1 to 300) |
| `OCR_MAX_PAGES` | `50` | Most pages to OCR in one document |
| `MAX_PDF_PAGES` | `300` | Largest accepted PDF page count |
| `MAX_UPLOAD_SIZE_MB` | `20` | Largest accepted file size |

The extra languages must be installed with Tesseract.

## Supported PDF types

| PDF type | Behavior |
|---|---|
| Normal text PDF | PyMuPDF text extraction; OCR status `not_required` |
| Scanned PDF | OCR if enabled and Tesseract is available |
| Mixed PDF | PyMuPDF for text pages, OCR for scanned pages |
| Blank PDF | Status `no_text`; page warnings; file is kept, no chunks stored |
| OCR disabled or Tesseract missing | Upload works; status `unavailable` |
| OCR failure | Upload works; status `failed` or `partial` with page warnings |

## Installation and Environment Configuration

1. Install the prerequisites above. Start Ollama and pull the model:
   `ollama pull qwen2.5:1.5b`.
2. Create a Python virtual environment and install the backend packages
   (see "Backend setup").
3. Copy `backend/.env.example` to `backend/.env` and change settings if
   needed. Never commit or share `backend/.env`.
4. Install the frontend packages (see "Frontend setup").
5. Optional: set `VITE_API_BASE_URL` in `frontend/.env` if the backend is not
   at `http://localhost:8000` (see "Frontend .env configuration").

All backend settings and their defaults are listed in `backend/.env.example`.
The OCR settings table above covers the OCR variables. `REGISTRY_DB_PATH`
and `MIN_SIMILARITY` are also read from `backend/.env`.

### Frontend .env configuration

The frontend reads one variable: `VITE_API_BASE_URL` (default
`http://localhost:8000`). To change it, copy `frontend/.env.example` to
`frontend/.env` and edit the value:

```bash
cd frontend
cp .env.example .env
```

```env
VITE_API_BASE_URL=http://localhost:8000
```

Do not commit `frontend/.env`.

## Backend setup

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env      # local settings; no API key is needed
uvicorn app.main:app --reload
```

Before the first start, set `AUTH_SECRET_KEY` in `backend/.env` to a random
string of at least 32 characters:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

For local HTTP development, also set `AUTH_DEV_MODE=true` so the refresh
cookie works on `http://localhost`. Keep `AUTH_DEV_MODE=false` and
`AUTH_COOKIE_SECURE=true` in production.

API docs: http://localhost:8000/docs

Ollama must be running locally with the model from `.env`
(`ollama pull qwen2.5:1.5b`).

## Frontend setup

```bash
cd frontend
npm install
npm run dev
```

App: http://localhost:5173

## Running the Application

1. Start Ollama (it must be running with the model from `.env`).
2. Start the backend in one terminal:

   ```bash
   cd backend
   .venv/Scripts/activate    # Windows; use source .venv/bin/activate on Linux/macOS
   uvicorn app.main:app --reload
   ```

   API docs: http://localhost:8000/docs

3. Start the frontend in a second terminal:

   ```bash
   cd frontend
   npm run dev
   ```

   App: http://localhost:5173

4. Create the first admin account (there is no public admin registration):

   ```bash
   cd backend
   python -m app.scripts.create_admin
   ```

5. Sign in as the admin. Upload HR PDFs in **Documents**, then assign them to
   employees. Employees create their own account at the registration page and
   wait for admin approval.

## Authentication and roles

- **Admin:** manages registrations, employees, documents and document
  assignments. Only an admin can upload, reindex or delete documents.
- **Employee:** signs in after approval and can chat only about documents
  assigned to their account.
- **Tokens:** login returns a short-lived access token in JSON and sets a
  refresh token in an HttpOnly cookie scoped to `/api/auth`. The cookie is
  rotated on refresh and cleared on logout.
- **First admin:** created with `python -m app.scripts.create_admin` from the
  `backend` folder. The script stops if an admin already exists.

## API Endpoints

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

Full request and response schemas are in the interactive docs at
http://localhost:8000/docs.

## Running Tests

```bash
cd backend
python -m pytest tests -q
```

Run the suite from the `backend` folder. The tests do not need Tesseract.
OCR tests use a fake image reader and also cover the "Tesseract not installed"
path.

## Synthetic Sample Documents

`backend/sample_documents/` contains four synthetic HR PDFs:
`synthetic_employee_handbook.pdf`, `synthetic_leave_policy_update.pdf`,
`synthetic_office_facilities.pdf` and `synthetic_remote_work_guidelines.pdf`.
They contain only fake test policies. Each page is marked
"SYNTHETIC TEST DATA - NOT A REAL COMPANY POLICY".

- `generate_sample_pdfs.py` recreates the sample PDFs.
- `run_e2e_check.py` runs an optional end-to-end check against a running
  backend. It writes `e2e_report.json`, which is generated output and is not
  committed.
- To try the app, upload any sample PDF in the frontend, then ask a question
  about it.

## Document management

- Each upload stores a SHA-256 checksum. A PDF with the same bytes as an
  existing document returns HTTP 409 with a clear message and is not indexed.
- Two different PDFs with the same filename are both kept.
- `MAX_PDF_PAGES` limits the page count; larger PDFs return HTTP 400.
- Delete removes the PDF file, the registry row and the ChromaDB chunks.
- Reindex updates the same document and replaces its chunks, so duplicates
  are not created.
- Citations are unique by document ID and page number, not by filename.

## Known Limitations

- No OCR for handwritten text or low-quality photos; results depend on scan
  quality.
- OCR adds one Tesseract run per scanned page, so large scans are slow.
- The local 1.5B model can add unrelated details or answer slightly
  differently between runs.
- The model answers only from the retrieved passages, so a missing passage
  gives the fallback even if another part of a PDF has the answer.
- Duplicate detection uses the exact file bytes. Two PDFs with the same text
  but different metadata or compression are treated as different files.
- Documents added before OCR support report `not_required` and keep their
  stored data.
