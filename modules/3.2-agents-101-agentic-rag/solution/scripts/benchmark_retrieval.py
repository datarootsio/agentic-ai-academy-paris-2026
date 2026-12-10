import os
import sys
import json
import time
import math
import argparse
from pathlib import Path
from pydantic import BaseModel, Field
from pydantic_ai import Agent

# Load environment variables from backend/.env
from dotenv import load_dotenv
backend_path = Path(__file__).resolve().parent.parent / "backend"
load_dotenv(dotenv_path=backend_path / ".env")

# Add backend directory to system path
sys.path.insert(0, str(backend_path))

from app.config import get_settings, Settings
from app.services.catalog import get_candy_catalog_service
from app.services.catalog_pg import PgCandyCatalogService
from app.services.llm import build_chat_model

# ---------------------------------------------------------------------------
# Langfuse Integration Setup
# ---------------------------------------------------------------------------
langfuse = None
try:
    from langfuse import Langfuse
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY")
    host = os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com")
    
    if public_key and secret_key:
        langfuse = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=host
        )
        print("Langfuse tracing enabled.")
    else:
        print("Langfuse tracing disabled (missing public/secret keys in environment).")
except ImportError:
    print("Langfuse package not installed. Tracing disabled.")


# ---------------------------------------------------------------------------
# LLM Judge Pydantic Schema and Agent Setup
# ---------------------------------------------------------------------------
class CandyMatch(BaseModel):
    code: str = Field(description="The exact product code from the retrieved list.")
    score: float = Field(description="Relevance score: 1.0 (excellent match), 0.5 (partial match), 0.0 (irrelevant or constraint violation).")
    reason: str = Field(description="A short justification for this score (<= 8 words).")


class JudgeOutput(BaseModel):
    matches: list[CandyMatch] = Field(description="Evaluation scores for the retrieved candies.")


# We will initialize this agent lazily if llm-judge mode is activated
judge_agent = None

def get_judge_agent(settings: Settings) -> Agent:
    global judge_agent
    if judge_agent is None:
        model = build_chat_model(settings.azure_openai)
        judge_agent = Agent(
            model=model,
            output_type=JudgeOutput,
            system_prompt=(
                "You are an objective evaluation judge for a candy shop search engine. "
                "Your task is to compare a list of retrieved candies against a shopper's query "
                "and a reference set of golden candies. "
                "For each retrieved candy, assign a score of: "
                "- 1.0 if it is an excellent match that satisfies the query and all constraints/allergens. "
                "- 0.5 if it is a partial match (e.g. correct flavor or category but misses specific brands or minor details). "
                "- 0.0 if it is irrelevant, or violates a strict allergen filter/weekday constraint. "
                "Be strict and precise. Provide a short reason (<= 8 words) for your score."
            )
        )
    return judge_agent


# ---------------------------------------------------------------------------
# Metric Calculators
# ---------------------------------------------------------------------------
def calculate_recall_at_10(scores: list[float]) -> float:
    # Graded recall: sum of relevance scores divided by 10 (since 10 items is maximum possible score)
    return sum(scores[:10]) / 10.0


def calculate_reciprocal_rank(scores: list[float]) -> float:
    for index, score in enumerate(scores[:10], start=1):
        if score > 0.0:
            return score / index
    return 0.0


def calculate_ndcg_at_10(scores: list[float]) -> float:
    dcg = 0.0
    for index, score in enumerate(scores[:10], start=1):
        if score > 0.0:
            dcg += score / math.log2(index + 1)
            
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, 11))
    return dcg / idcg


# ---------------------------------------------------------------------------
# Evaluation Execution Loop
# ---------------------------------------------------------------------------
def format_judge_prompt(query: str, filters: dict, golden: list[dict], retrieved: list[dict]) -> str:
    lines = [
        f"Shopper Query: {query}",
        f"Constraints: {json.dumps(filters)}",
        "",
        "Golden Reference Candies (perfect relevance):"
    ]
    for idx, c in enumerate(golden, 1):
        lines.append(f"{idx}. Code: {c['code']} | Name: {c['name']} | Brand: {c['brand']} | Category: {c['category']} | Allergens: {c['allergens']}")
        
    lines.append("")
    lines.append("Retrieved Candies to Evaluate:")
    for idx, c in enumerate(retrieved, 1):
        lines.append(f"{idx}. Code: {c['code']} | Name: {c['name']} | Brand: {c['brand']} | Category: {c['category']} | Allergens: {c['allergens']}")
        
    lines.append("")
    lines.append("Evaluate each of the retrieved candies list and return the score and reason for each code.")
    return "\n".join(lines)


def evaluate_service(service, golden_data: list[dict], mode: str, config_name: str, settings: Settings) -> list[dict]:
    results = []
    
    # Initialize Langfuse root span trace if active
    root_cm = None
    if langfuse:
        root_cm = langfuse.start_as_current_observation(
            name="retrieval-benchmark-run",
            as_type="span",
            input={"mode": mode, "config": config_name}
        )
        root_cm.__enter__()
        
    try:
        for q in golden_data:
            query_text = q["query"]
            excluded_allergens = set(q["filters"].get("excluded_allergens") or [])
            available_weekday = q["filters"].get("available_weekday")
            
            # Start Langfuse span
            query_cm = None
            query_span = None
            if langfuse:
                query_cm = langfuse.start_as_current_observation(
                    name="query-retrieval",
                    as_type="span",
                    input={
                        "query": query_text,
                        "filters": q["filters"]
                    }
                )
                query_span = query_cm.__enter__()
                
            start_time = time.perf_counter()
            products = service.find_relevant_products(
                query=query_text,
                limit=10,
                excluded_allergens=excluded_allergens,
                available_weekday=available_weekday
            )
            end_time = time.perf_counter()
            latency_ms = (end_time - start_time) * 1000.0
            
            retrieved_details = [
                {
                    "code": p.product_id,
                    "name": p.display_name,
                    "brand": p.brand,
                    "category": p.category,
                    "allergens": p.allergens
                }
                for p in products
            ]
            
            # Determine relevance scores
            scores = []
            judge_matches = []
            
            if mode == "code":
                # Config A: exact matching on codes
                golden_codes = {c["code"] for c in q["relevant_candies"]}
                for p in products:
                    score = 1.0 if p.product_id in golden_codes else 0.0
                    scores.append(score)
            elif mode == "llm-judge":
                # Config B: LLM Judge evaluation
                judge = get_judge_agent(settings)
                prompt = format_judge_prompt(query_text, q["filters"], q["relevant_candies"], retrieved_details)
                
                # Trace LLM generation
                gen_cm = None
                gen_span = None
                if langfuse:
                    gen_cm = langfuse.start_as_current_observation(
                        name="llm-judge-eval",
                        as_type="generation",
                        input=prompt,
                        model=settings.azure_openai.deployment
                    )
                    gen_span = gen_cm.__enter__()
                    
                try:
                    run_result = judge.run_sync(prompt)
                    output = run_result.output
                    
                    if gen_span:
                        gen_span.update(output=output.model_dump_json())
                        
                    scores_by_code = {item.code: item.score for item in output.matches}
                    judge_matches = [{"code": item.code, "score": item.score, "reason": item.reason} for item in output.matches]
                    
                    for p in products:
                        score = scores_by_code.get(p.product_id, 0.0)
                        scores.append(score)
                except Exception as e:
                    print(f"Error calling LLM Judge for query '{query_text}': {e}")
                    if gen_span:
                        gen_span.update(level="ERROR", status_message=str(e))
                        
                    # Fallback to binary exact match in case LLM judge fails
                    golden_codes = {c["code"] for c in q["relevant_candies"]}
                    scores = [1.0 if p.product_id in golden_codes else 0.0 for p in products]
                finally:
                    if gen_cm:
                        gen_cm.__exit__(None, None, None)
                        
            # Calculate standard retrieval metrics
            recall = calculate_recall_at_10(scores)
            rr = calculate_reciprocal_rank(scores)
            ndcg = calculate_ndcg_at_10(scores)
            
            # Update Langfuse span and log metrics
            if query_span:
                query_span.update(
                    output={
                        "retrieved_products": retrieved_details,
                        "scores": scores,
                        "judge_details": judge_matches
                    },
                    metadata={
                        "latency_ms": latency_ms,
                        "recall_at_10": recall,
                        "mrr": rr,
                        "ndcg_at_10": ndcg
                    }
                )
                # Log metrics as scores in Langfuse
                trace_id = langfuse.get_current_trace_id()
                obs_id = langfuse.get_current_observation_id()
                langfuse.create_score(name="Recall@10", value=recall, trace_id=trace_id, observation_id=obs_id)
                langfuse.create_score(name="MRR", value=rr, trace_id=trace_id, observation_id=obs_id)
                langfuse.create_score(name="NDCG@10", value=ndcg, trace_id=trace_id, observation_id=obs_id)
                langfuse.create_score(name="Latency_ms", value=latency_ms, trace_id=trace_id, observation_id=obs_id)
                
            if query_cm:
                query_cm.__exit__(None, None, None)
                
            results.append({
                "query_id": q["query_id"],
                "query": query_text,
                "difficulty": q["difficulty"],
                "recall": recall,
                "rr": rr,
                "ndcg": ndcg,
                "latency": latency_ms
            })
    finally:
        if root_cm:
            root_cm.__exit__(None, None, None)
        
    return results


def print_summary_table(name: str, results: list[dict]):
    print(f"\n### Detailed Results for {name}\n")
    print("| Query ID | Difficulty | Query | Recall@10 | Reciprocal Rank | NDCG@10 | Latency (ms) |")
    print("|---|---|---|---|---|---|---|")
    for r in results:
        print(f"| {r['query_id']} | {r['difficulty'].upper()} | {r['query']} | {r['recall']:.2f} | {r['rr']:.4f} | {r['ndcg']:.4f} | {r['latency']:.1f} |")


def aggregate_metrics(results: list[dict]) -> dict:
    overall = {"recall": 0.0, "rr": 0.0, "ndcg": 0.0, "latency": 0.0, "count": 0}
    by_difficulty = {}
    
    for r in results:
        diff = r["difficulty"]
        if diff not in by_difficulty:
            by_difficulty[diff] = {"recall": 0.0, "rr": 0.0, "ndcg": 0.0, "latency": 0.0, "count": 0}
            
        for score_dict in [overall, by_difficulty[diff]]:
            score_dict["recall"] += r["recall"]
            score_dict["rr"] += r["rr"]
            score_dict["ndcg"] += r["ndcg"]
            score_dict["latency"] += r["latency"]
            score_dict["count"] += 1
            
    # Compute averages
    for sd in [overall] + list(by_difficulty.values()):
        c = sd["count"]
        sd["avg_recall"] = sd["recall"] / c
        sd["avg_mrr"] = sd["rr"] / c
        sd["avg_ndcg"] = sd["ndcg"] / c
        sd["avg_latency"] = sd["latency"] / c
        
    return {"overall": overall, "by_difficulty": by_difficulty}


def main():
    parser = argparse.ArgumentParser(description="Evaluate the candy shop retrieval system.")
    parser.add_argument(
        "--mode",
        choices=["code", "llm-judge"],
        default="code",
        help="Evaluation mode: code (exact match) or llm-judge (LLM-assigned relevance)."
    )
    args = parser.parse_args()
    
    golden_file = Path(__file__).resolve().parent.parent / "data" / "golden_dataset.json"
    if not golden_file.exists():
        print(f"Error: Golden dataset not found at {golden_file}")
        sys.exit(1)
        
    with open(golden_file, encoding="utf-8") as f:
        golden_data = json.load(f)
        
    print(f"Loaded {len(golden_data)} golden queries. Running in **{args.mode.upper()}** mode.")
    
    settings = get_settings()
    
    # 1. Config A: BM25 (In-memory)
    print("\nEvaluating Config A: BM25 (In-memory)...")
    bm25_service = get_candy_catalog_service()
    bm25_results = evaluate_service(bm25_service, golden_data, args.mode, "BM25 (In-memory)", settings)
    bm25_metrics = aggregate_metrics(bm25_results)
    
    # 2. Config B: Postgres Hybrid (No Rerank)
    print("\nEvaluating Config B: Postgres Hybrid (No Reranker)...")
    settings_no_rr = Settings()
    settings_no_rr.retrieval_rerank_enabled = False
    hybrid_service = PgCandyCatalogService(settings_no_rr)
    hybrid_results = evaluate_service(hybrid_service, golden_data, args.mode, "Postgres Hybrid (No Reranker)", settings)
    hybrid_metrics = aggregate_metrics(hybrid_results)
    
    # 3. Config C: Postgres Hybrid + Reranker
    print("\nEvaluating Config C: Postgres Hybrid + LLM Reranking...")
    settings_rr = Settings()
    settings_rr.retrieval_rerank_enabled = True
    rerank_service = PgCandyCatalogService(settings_rr)
    rerank_results = evaluate_service(rerank_service, golden_data, args.mode, "Postgres Hybrid + Reranking", settings)
    rerank_metrics = aggregate_metrics(rerank_results)
    
    # Print comparison report
    print("\n" + "="*50)
    print(f" RETRIEVAL SYSTEM EVALUATION COMPARISON REPORT (MODE: {args.mode.upper()})")
    print("="*50)
    
    print("\n### Overall Summary Table\n")
    print("| Configuration | Mean Recall@10 | Mean MRR | Mean NDCG@10 | Mean Latency (ms) |")
    print("|---|---|---|---|---|")
    print(f"| BM25 (In-memory) | {bm25_metrics['overall']['avg_recall']:.4f} | {bm25_metrics['overall']['avg_mrr']:.4f} | {bm25_metrics['overall']['avg_ndcg']:.4f} | {bm25_metrics['overall']['avg_latency']:.1f} |")
    print(f"| Postgres Hybrid (No Rerank) | {hybrid_metrics['overall']['avg_recall']:.4f} | {hybrid_metrics['overall']['avg_mrr']:.4f} | {hybrid_metrics['overall']['avg_ndcg']:.4f} | {hybrid_metrics['overall']['avg_latency']:.1f} |")
    print(f"| Postgres Hybrid + Reranking | {rerank_metrics['overall']['avg_recall']:.4f} | {rerank_metrics['overall']['avg_mrr']:.4f} | {rerank_metrics['overall']['avg_ndcg']:.4f} | {rerank_metrics['overall']['avg_latency']:.1f} |")
    
    print("\n### Summary Grouped by Difficulty\n")
    for diff in ["easy", "medium", "hard", "very hard"]:
        print(f"#### Difficulty: {diff.upper()}\n")
        print("| Configuration | Mean Recall@10 | Mean MRR | Mean NDCG@10 | Mean Latency (ms) |")
        print("|---|---|---|---|---|")
        
        m_bm25 = bm25_metrics["by_difficulty"].get(diff, {"avg_recall": 0, "avg_mrr": 0, "avg_ndcg": 0, "avg_latency": 0})
        m_hybrid = hybrid_metrics["by_difficulty"].get(diff, {"avg_recall": 0, "avg_mrr": 0, "avg_ndcg": 0, "avg_latency": 0})
        m_rerank = rerank_metrics["by_difficulty"].get(diff, {"avg_recall": 0, "avg_mrr": 0, "avg_ndcg": 0, "avg_latency": 0})
        
        print(f"| BM25 (In-memory) | {m_bm25['avg_recall']:.4f} | {m_bm25['avg_mrr']:.4f} | {m_bm25['avg_ndcg']:.4f} | {m_bm25['avg_latency']:.1f} |")
        print(f"| Postgres Hybrid (No Rerank) | {m_hybrid['avg_recall']:.4f} | {m_hybrid['avg_mrr']:.4f} | {m_hybrid['avg_ndcg']:.4f} | {m_hybrid['avg_latency']:.1f} |")
        print(f"| Postgres Hybrid + Reranking | {m_rerank['avg_recall']:.4f} | {m_rerank['avg_mrr']:.4f} | {m_rerank['avg_ndcg']:.4f} | {m_rerank['avg_latency']:.1f} |")
        print()
        
    print_summary_table("BM25 (In-memory)", bm25_results)
    print_summary_table("Postgres Hybrid (No Rerank)", hybrid_results)
    print_summary_table("Postgres Hybrid + Reranking", rerank_results)

    # Flush Langfuse to make sure all events are uploaded
    if langfuse:
        print("\nFlushing Langfuse traces...")
        langfuse.flush()
        print("Langfuse flush completed.")


if __name__ == "__main__":
    main()
