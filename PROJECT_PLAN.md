# HR PDF Chatbot - Project Plan

## Goal

Let users upload HR PDF files and ask questions. Answers cite the source
document and page.

## Architecture

- `backend/app/main.py` creates the app and includes the routers.
- `routes/` - HTTP endpoints only: upload, chat, documents.
- `services/` - one module per job:
  - `pdf_processor.py` - PDF to text
  - `text_chunker.py` - text to chunks
  - `embedding_service.py` - text to vectors
  - `vector_store.py` - ChromaDB storage
  - `retrieval_service.py` - question to top chunks
  - `llm_service.py` - chat completion call
  - `rag_service.py` - retrieval plus LLM answer
- `schemas/` - request and response models.
- `prompts/` - prompt text.

## Steps

1. PDF upload and text extraction.
2. Chunking and embeddings into ChromaDB.
3. Question retrieval and LLM answer with sources.
4. Document list and delete.
5. Frontend upload, document list and chat UI.
6. Tests for processing, embeddings, retrieval and chat.

## Notes

Uploaded PDFs and ChromaDB data stay out of git. API keys stay in `.env`.
