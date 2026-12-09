# Candy Counter: Agentic solution

Reference app for module 3.1, built around an agent. It has two parts:

- `backend/`: FastAPI app with a Pydantic AI agent and typed tools, calling an Azure
  OpenAI deployment (port 8000).
- `frontend/`: React + Vite chat UI (port 5173).

## Prerequisites

- [`uv`](https://docs.astral.sh/uv/) (it installs Python 3.13 for you)
- Node.js and npm
- An Azure OpenAI resource with a deployment, such as `gpt-4.1-mini`

## Run the app

Run all commands from this folder (`solution/Agentic/`).

The backend reads the catalog from `data/curated_catalog.json`, a committed copy of the
module's `assets/curated_catalog.json`. Unlike the GenAI solution, this build keeps the cart and bookings in memory. It does not
write `bookings.json` or enforce the five-bookings-per-day cap, and a backend restart
clears everything.

### 1. Configure the backend

```bash
cp backend/.env.example backend/.env
```

Fill in `backend/.env`:

| Variable | Value |
| --- | --- |
| `AZURE_OPENAI_API_KEY` | API key of your Azure OpenAI resource |
| `AZURE_OPENAI_ENDPOINT` | Resource URL; it may end in `/openai/v1/` |
| `AZURE_OPENAI_DEPLOYMENT` | Deployment name, e.g. `gpt-4.1-mini` |
| `FRONTEND_URL` | Frontend origin allowed by CORS, default `http://localhost:5173` |

### 2. Start the backend (terminal 1)

```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload
```

Check that it is up: `curl http://127.0.0.1:8000/health` returns
`"azureOpenAIConfigured": true`.

### 3. Start the frontend (terminal 2)

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. The frontend calls the backend at `VITE_API_URL`, which
defaults to `http://127.0.0.1:8000`.

If Vite picks another port (for example 5174 because 5173 is taken), set `FRONTEND_URL`
in `backend/.env` to that port and restart the backend. Otherwise CORS blocks the requests.

## Run it next to the GenAI solution

Both solutions use ports 8000 and 5173 by default. To run this one alongside GenAI, give
it its own ports:

```bash
# terminal 1
cd backend
uv run uvicorn app.main:app --reload --port 8001

# terminal 2
cd frontend
VITE_API_URL=http://127.0.0.1:8001 npm run dev
```

Set `FRONTEND_URL` in `backend/.env` to the port Vite reports (usually
`http://localhost:5174`).

## Run the tests

The tests use `unittest`.

```bash
cd backend
uv run python -m unittest discover tests
```

## More

- `backend/README.md`: routes and backend layout.
- `backend/logs/chat_trace.log`: trace of each chat turn, written while the app runs.
