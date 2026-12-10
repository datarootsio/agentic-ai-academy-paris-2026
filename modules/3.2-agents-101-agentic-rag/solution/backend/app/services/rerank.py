"""LLM reranking stage for hybrid retrieval.

After weighted RRF fuses the lexical and semantic arms, the top candidates are
handed to the chat model to reorder by true relevance to the user's query. The
model returns a relevance score (0-100) and a short reason per candidate. On any
failure the caller falls back to the RRF order, so reranking is best-effort.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.models import Model
from app.services.observability import trace_observation


@dataclass(frozen=True)
class RerankCandidate:
    code: str
    name: str
    brand: str | None
    category: str | None
    snippet: str


class RerankedItem(BaseModel):
    code: str = Field(description="The exact product code from the candidate list.")
    score: float = Field(ge=0, le=100, description="Relevance to the query, 0-100.")
    reason: str = Field(default="", description="Brief justification (<=12 words).")


class RerankResult(BaseModel):
    items: list[RerankedItem]


_SYSTEM_PROMPT = (
    "You rerank candy product search results. Given a shopper query and numbered "
    "candidates, score each candidate 0-100 by how well it satisfies the query "
    "(flavour, type, brand, dietary intent). Return every candidate's code exactly "
    "as given, a score, and a short reason. Do not invent codes."
)

rerank_agent = Agent(output_type=RerankResult, system_prompt=_SYSTEM_PROMPT)


def _build_prompt(query: str, candidates: list[RerankCandidate]) -> str:
    lines = [f'Shopper query: "{query}"', "", "Candidates:"]
    for index, candidate in enumerate(candidates, start=1):
        descriptor = " | ".join(
            part
            for part in (
                candidate.name,
                candidate.brand,
                candidate.category,
                candidate.snippet,
            )
            if part
        )
        lines.append(f"{index}. [code={candidate.code}] {descriptor}")
    lines.append("")
    lines.append("Score every candidate by relevance to the query.")
    return "\n".join(lines)


def llm_rerank(
    query: str,
    candidates: list[RerankCandidate],
    model: Model,
    top_k: int,
) -> list[RerankedItem]:
    """Return candidates reordered by LLM relevance score, best first.

    Raises on model/parse failure; callers should fall back to RRF order.
    """

    if not candidates:
        return []

    prompt = _build_prompt(query, candidates)
    with trace_observation(
        name="llm-rerank",
        as_type="generation",
        input=prompt
    ) as gen_span:
        result = rerank_agent.run_sync(prompt, model=model)
        if gen_span:
            gen_span.update(output=result.output.model_dump_json())

        valid_codes = {candidate.code for candidate in candidates}
        scored = [item for item in result.output.items if item.code in valid_codes]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]
