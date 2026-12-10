# FastAPI Backend

Minimal backend scaffold for the candy ordering chatbot.

## Environment

The backend reads Azure OpenAI config from `backend/.env`.

The chat model (agent, reranker, benchmark judge) is built in
`app/services/llm.py::build_chat_model`. It uses the OpenAI **Responses API** on
Azure's v1 endpoint, so `AZURE_OPENAI_ENDPOINT` can be the bare resource URL
(`https://your-resource.openai.azure.com/`) or end in `/openai/v1/`, and the chat
side needs no API version. Embeddings still use the classic Azure client and need
`AZURE_OPENAI_EMBEDDING_API_VERSION`.

```bash
AZURE_OPENAI_API_KEY=your_api_key_here
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/openai/v1/
AZURE_OPENAI_DEPLOYMENT=gpt-4.1-mini
AZURE_OPENAI_EMBEDDING_ENDPOINT=https://qna-bot-resource.cognitiveservices.azure.com/
AZURE_OPENAI_EMBEDDING_MODEL=text-embedding-3-large
AZURE_OPENAI_EMBEDDING_DEPLOYMENT=text-embedding-3-large-2
AZURE_OPENAI_EMBEDDING_API_VERSION=2024-12-01-preview
AZURE_OPENAI_EMBEDDING_DIMENSIONS=1536

PGHOST=agentic-ai-academy.postgres.database.azure.com
PGUSER=ali.al-gburi@dataroots.io
PGPORT=5432
PGDATABASE=postgres

# Langfuse Observability & Tracing (optional, defaults to cloud if host omitted)
LANGFUSE_PUBLIC_KEY=pk-lf-candy-shop-local
LANGFUSE_SECRET_KEY=sk-lf-candy-shop-local
LANGFUSE_HOST=http://localhost:3000
```

Postgres scripts use an Azure AD access token by default. You can also provide
`PGPASSWORD` yourself, but do not commit it.

## Candy Embeddings In Postgres

All Postgres operations live in reviewable SQL files under `../db/sql`.

```bash
uv run --with pyarrow --with "psycopg[binary]" \
  python ../scripts/load_candy_embeddings_to_pg.py --limit 100
```

Remove `--limit` when the sample load looks good.

## Setup

```bash
cd backend
uv sync
```

## Run

```bash
cd backend
uv run uvicorn app.main:app --reload
```

The API will be available at `http://127.0.0.1:8000`.

## One-off Commands

```bash
cd backend
uv run python -m compileall app
```

## Routes

- `GET /` basic app status
- `GET /health` health check with Azure OpenAI config status
- `POST /api/chat` agent endpoint backed by Pydantic AI and Azure OpenAI

## Pydantic Scaffolding

- `app/config.py` holds typed app settings loaded from `.env`
- `app/schemas/chat.py` holds request and response models
- `app/services/agent.py` contains the Pydantic AI agent, typed tools, and in-memory sessions
