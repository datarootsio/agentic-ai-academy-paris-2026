# FastAPI Backend

Minimal backend scaffold for the candy ordering chatbot.

## Environment

The backend reads Azure OpenAI config from `backend/.env`. It calls the deployment
through the OpenAI Responses API on Azure's v1 endpoint, so no `api_version` is needed.
`AZURE_OPENAI_ENDPOINT` may be the bare resource URL or end in `/openai/v1/`.

```bash
AZURE_OPENAI_API_KEY=your_api_key_here
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/openai/v1/
AZURE_OPENAI_DEPLOYMENT=gpt-4.1-mini
```

## Setup

```bash
cd backend
uv sync
```

## Test

```bash
cd backend
uv run python -m unittest discover tests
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
