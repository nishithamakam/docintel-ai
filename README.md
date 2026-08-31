# DocIntel AI

AI Document Intelligence & Workflow System (RAG).

Upload a PDF, Word, PowerPoint or text file and ask questions about it. Answers come
with page citations, the source chunks they came from, and a faithfulness score that
flags any claim the documents don't support.

## How it works

A question passes through five specialized agents instead of one big prompt:

| Agent | Job |
|-------|-----|
| **Condenser** | Rewrites a follow-up ("why?") into a standalone question. Skipped on the first turn. |
| **Retriever** | Finds the most similar chunks in the FAISS index. |
| **Analyst** | Extracts specific facts from those chunks, with citations. |
| **Reporter** | Writes the answer using only those facts. |
| **Critic** | Re-checks the answer against the sources and scores it 0–1. |

The Critic's verdict is shown for every answer, not buried in a log.

## Setup

Requires Python 3.10+ and Node 20+.

```bash
# Backend
cd backend
python -m venv venv
venv\Scripts\Activate.ps1        # or: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env             # then fill in OPENAI_API_KEY + OPENAI_BASE_URL

# Frontend
cd ../frontend
npm install
```

## Running

Two terminals:

```bash
cd backend && uvicorn app.main:app --reload --port 8000
cd frontend && npm run dev
```

Open http://localhost:5173. API docs at http://localhost:8000/docs.
