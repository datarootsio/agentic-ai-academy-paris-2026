# FastAPI Backend

Minimal backend scaffold for the candy ordering chatbot.

## Environment

The backend reads Azure OpenAI config from `backend/.env`. It calls the deployment
through the OpenAI Responses API on Azure's v1 endpoint, so no `api_version` is needed.
`AZURE_OPENAI_ENDPOINT` may be the bare resource URL or end in `/openai/v1/`.

```bash
AZURE_OPENAI_API_KEY=your_api_key_here
AZURE_OPENAI_ENDPOINT=https://qna-bot-resource.openai.azure.com/openai/v1/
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

The catalog lives in `../data/curated_catalog.json`, a committed copy of the module's
`assets/curated_catalog.json`. Bookings go to `../data/bookings.json`, which the backend
creates on the first booking (gitignored).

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
- `POST /api/chat` chat endpoint backed by Azure OpenAI
- `POST /api/orders` pickup booking endpoint. Confirmed bookings are stored in
  `../data/bookings.json`, with a maximum of five bookings per pickup date.

## Pydantic Scaffolding

- `app/config.py` holds typed app settings loaded from `.env`
- `app/schemas/chat.py` holds request and response models
- `app/services/llm.py` is a thin Azure OpenAI service wrapper you can replace or extend when you add orchestration
- `app/services/azure_model.py` builds the Pydantic AI `OpenAIResponsesModel` for the deployment
