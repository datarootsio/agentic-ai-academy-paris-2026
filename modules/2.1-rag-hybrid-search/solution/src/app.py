"""RAG bot — FastAPI entry point."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from textwrap import dedent

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from psycopg import AsyncConnection, OperationalError
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import UndefinedTable
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict
from pydantic_ai import Agent
from pydantic_ai.models.openai import (
    OpenAIResponsesModel,
    OpenAIResponsesModelSettings,
)
from pydantic_ai.providers.openai import OpenAIProvider

from retrieval import (
    EMBED_DIM,
    QueryResult,
    hybrid_search,
    keyword_search,
    semantic_search,
    table_stats,
    v1_endpoint,
)

load_dotenv(Path(__file__).parents[1] / ".env")

# The shared server and login, ending in the database built in module 1.2: your
# own (`rag_<name>`) if your 1.2 run finished, else the trainer's (`rag_trainer`).
PG_URL = os.environ["PG_URL"]
DATABASE = conninfo_to_dict(PG_URL).get("dbname")
FALLBACK_DATABASE = "rag_trainer"
AZURE_OPENAI_ENDPOINT = v1_endpoint(os.environ["AZURE_OPENAI_ENDPOINT"])
AZURE_OPENAI_API_KEY = os.environ["AZURE_OPENAI_API_KEY"]
GEN_MODEL = "gpt-6-luna"
SYSTEM_PROMPT = (
    "You are a helpful assistant. Answer using only the provided context. "
    "If the context doesn't contain enough information, say so. "
    "Do not use any information that is not in the context, and do not make up answers."
)
_SEARCH = {
    "semantic": semantic_search,
    "keyword": keyword_search,
    "hybrid": hybrid_search,
}
MODE = os.getenv("MODE", "hybrid")


async def check_library() -> None:
    """Fail at startup, with the way out, if PG_URL's database has no usable `chunks`.

    One plain connection instead of the pool: a wrong database name then fails
    at once with Postgres' own message, instead of a pool timeout.
    """
    hint = f"Finish your 1.2 run, or end PG_URL in /{FALLBACK_DATABASE} in .env."
    try:
        async with await AsyncConnection.connect(PG_URL) as conn:
            stats = await table_stats(conn)
    except (OperationalError, UndefinedTable) as e:
        raise RuntimeError(
            f"No readable `chunks` in database {DATABASE!r}: {e}\n{hint}"
        ) from e
    if not stats.usable:
        raise RuntimeError(
            f"`chunks` in {DATABASE!r} has {stats.rows} rows of {stats.dims} dims, "
            f"expected rows of {EMBED_DIM} dims. {hint}"
        )
    print(f"Retrieving from {DATABASE}: {stats.rows} chunks")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Check the table, then open one pool for the app's lifetime."""
    await check_library()
    async with AsyncConnectionPool(PG_URL) as pool:
        app.state.pool = pool
        yield


app = FastAPI(lifespan=lifespan)


class RagAnswer(BaseModel):
    """Structured output for the RAG agent."""

    answer: str


class RagSource(BaseModel):
    """Answer sources."""

    model_config = ConfigDict(extra="ignore")

    id: int
    source: str


class RagResponse(RagAnswer):
    """Endpoint response."""

    sources: list[RagSource] = []


# gpt-6-luna is a reasoning model, served through the Responses API on Azure's
# v1 endpoint. It accepts `temperature` only with reasoning off, which also suits
# the task: the answer is in the retrieved context, not a puzzle. `temperature=0`
# keeps answers close to repeatable for the benchmark (the Responses API has no
# `seed`). Not stored: by default the Responses API keeps every request.
rag_agent = Agent(
    model=OpenAIResponsesModel(
        GEN_MODEL,
        provider=OpenAIProvider(
            base_url=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY
        ),
    ),
    output_type=RagAnswer,
    system_prompt=SYSTEM_PROMPT,
    model_settings=OpenAIResponsesModelSettings(
        openai_reasoning_effort="none", openai_store=False, temperature=0
    ),
)


async def answer(query: str, chunks: list[QueryResult]) -> RagResponse:
    """Run the LLM over the retrieved chunks and return the answer + source list."""
    if not chunks:
        return RagResponse(answer="I don't have enough information to answer that.")

    context = "\n\n---\n\n".join(c.content for c in chunks)
    prompt = dedent(f"""\
        Context:
        {context}

        Question: {query}""")
    result = await rag_agent.run(prompt)
    return RagResponse(
        answer=result.output.answer,
        sources=[RagSource(**asdict(c)) for c in chunks],
    )


@app.get("/ask")
async def ask(query: str, request: Request) -> RagResponse:
    """HTTP entry point — retrieve relevant chunks and answer `query`."""
    search = _SEARCH.get(MODE, hybrid_search)
    return await answer(query, await search(query, request.app.state.pool))
