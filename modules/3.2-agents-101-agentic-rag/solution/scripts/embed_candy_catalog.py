from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterator

import pyarrow as pa
import pyarrow.parquet as pq
import tiktoken
from openai import APIConnectionError, APIStatusError, APITimeoutError, AzureOpenAI, RateLimitError


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = REPO_ROOT / "data" / "candy.parquet"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "data" / "candy_embeddings"
DEFAULT_ENV_FILE = REPO_ROOT / "backend" / ".env"
DEFAULT_EMBEDDING_DIMENSIONS = 1536
DEFAULT_ROWS_PER_OUTPUT_FILE = 5000
DEFAULT_EMBEDDING_MAX_ATTEMPTS = 8
SPLITTABLE_SERVER_ERROR_ATTEMPTS = 3
MAX_LOGGED_SAMPLE_CODES = 5
LOGGER = logging.getLogger("candy_embeddings")
EMBEDDING_COLUMNS = [
    "product_name",
    "generic_name",
    "brands",
    "categories",
    "categories_tags",
    "food_groups_tags",
    "compared_to_category",
    "ingredients_text",
    "labels",
    "labels_tags",
]
METADATA_COLUMNS = [
    "code",
    "product_name",
    "brands",
    "categories",
    "categories_tags",
    "food_groups_tags",
    "allergens_tags",
    "traces_tags",
    "nutriscore_grade",
    "availability",
]
LOCALIZED_COLUMNS = {"product_name", "generic_name", "ingredients_text"}
LIST_COLUMNS = {"categories_tags", "food_groups_tags", "labels_tags"}
FIELD_LABELS = {
    "product_name": "Name",
    "generic_name": "Description",
    "brands": "Brand",
    "categories": "Category",
    "categories_tags": "Category tags",
    "food_groups_tags": "Food groups",
    "compared_to_category": "Compared category",
    "ingredients_text": "Ingredients",
    "labels": "Labels",
    "labels_tags": "Label tags",
}
AVAILABILITY_TYPE = pa.struct(
    [
        pa.field("cadence", pa.string()),
        pa.field("made_on", pa.list_(pa.string())),
        pa.field(
            "monthly_rule",
            pa.struct(
                [
                    pa.field("ordinal", pa.string()),
                    pa.field("weekday", pa.string()),
                ]
            ),
        ),
        pa.field("batch_label", pa.string()),
        pa.field("pickup_window_days", pa.int32()),
    ]
)
OUTPUT_SCHEMA = pa.schema(
    [
        pa.field("code", pa.string()),
        pa.field("product_name", pa.string()),
        pa.field("brands", pa.string()),
        pa.field("categories", pa.string()),
        pa.field("categories_tags", pa.list_(pa.string())),
        pa.field("food_groups_tags", pa.list_(pa.string())),
        pa.field("allergens_tags", pa.list_(pa.string())),
        pa.field("traces_tags", pa.list_(pa.string())),
        pa.field("nutriscore_grade", pa.string()),
        pa.field("availability", AVAILABILITY_TYPE),
        pa.field("embedding_text", pa.string()),
        pa.field("embedding_token_count", pa.int32()),
        pa.field("embedding_was_truncated", pa.bool_()),
        pa.field("embedding_model", pa.string()),
        pa.field("embedding_deployment", pa.string()),
        pa.field("embedding_dimensions", pa.int32()),
        pa.field("embedding", pa.list_(pa.float32())),
    ]
)


@dataclass(frozen=True)
class EmbeddingConfig:
    endpoint: str
    model: str | None
    deployment: str
    api_version: str
    api_key: str
    dimensions: int


@dataclass(frozen=True)
class EmbeddedBatch:
    rows: list[dict[str, Any]]
    vectors: list[list[float]]
    model: str
    dimension: int
    truncated_rows: int


@dataclass(frozen=True)
class OutputState:
    existing_rows: int
    next_part_index: int


def configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )


def log_event(level: int, event: str, **fields: Any) -> None:
    LOGGER.log(level, json.dumps({"event": event, **fields}, default=str))


def safe_response_headers(headers: Any) -> dict[str, str]:
    if not headers:
        return {}

    allowed_headers = {
        "apim-request-id",
        "content-length",
        "content-type",
        "date",
        "ms-azureml-model-error-reason",
        "ms-azureml-model-error-statuscode",
        "retry-after",
        "x-envoy-upstream-service-time",
        "x-ms-client-request-id",
        "x-ms-error-code",
        "x-ms-region",
        "x-ms-request-id",
        "x-request-id",
    }
    return {
        key: value
        for key, value in dict(headers).items()
        if key.casefold() in allowed_headers
    }


def batch_diagnostics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    token_counts = [int(row.get("embedding_token_count") or 0) for row in rows]
    text_lengths = [len(row.get("embedding_text") or "") for row in rows]
    return {
        "rows": len(rows),
        "tokens": sum(token_counts),
        "min_tokens": min(token_counts, default=0),
        "max_tokens": max(token_counts, default=0),
        "avg_tokens": round(sum(token_counts) / len(token_counts), 2)
        if token_counts
        else 0,
        "min_chars": min(text_lengths, default=0),
        "max_chars": max(text_lengths, default=0),
        "avg_chars": round(sum(text_lengths) / len(text_lengths), 2)
        if text_lengths
        else 0,
        "sample_codes": [row.get("code") for row in rows[:MAX_LOGGED_SAMPLE_CODES]],
    }


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_config(env_file: Path) -> EmbeddingConfig:
    load_dotenv(env_file)
    endpoint = os.environ.get("AZURE_OPENAI_EMBEDDING_ENDPOINT")
    model = os.environ.get("AZURE_OPENAI_EMBEDDING_MODEL")
    deployment = os.environ.get("AZURE_OPENAI_EMBEDDING_DEPLOYMENT")
    api_version = os.environ.get("AZURE_OPENAI_EMBEDDING_API_VERSION") or "2024-12-01-preview"
    api_key = os.environ.get("AZURE_OPENAI_API_KEY")
    dimensions_value = os.environ.get("AZURE_OPENAI_EMBEDDING_DIMENSIONS")
    dimensions = (
        int(dimensions_value)
        if dimensions_value
        else DEFAULT_EMBEDDING_DIMENSIONS
    )

    if dimensions <= 0:
        raise RuntimeError("AZURE_OPENAI_EMBEDDING_DIMENSIONS must be positive.")

    missing = [
        name
        for name, value in {
            "AZURE_OPENAI_API_KEY": api_key,
            "AZURE_OPENAI_EMBEDDING_ENDPOINT": endpoint,
            "AZURE_OPENAI_EMBEDDING_DEPLOYMENT": deployment,
            "AZURE_OPENAI_EMBEDDING_API_VERSION": api_version,
        }.items()
        if not value
    ]
    if missing:
        raise RuntimeError(f"Missing required environment values: {', '.join(missing)}")

    return EmbeddingConfig(
        endpoint=endpoint or "",
        model=model,
        deployment=deployment or "",
        api_version=api_version,
        api_key=api_key or "",
        dimensions=dimensions,
    )


def localized_texts(value: Any) -> list[str]:
    if not value:
        return []

    texts: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue

        text = item.get("text")
        if text and text not in seen:
            texts.append(text)
            seen.add(text)

    return texts


def preferred_localized_text(value: Any) -> str:
    if not value:
        return ""

    for preferred_language in ("main", "en"):
        for item in value:
            if (
                isinstance(item, dict)
                and item.get("lang") == preferred_language
                and item.get("text")
            ):
                return item["text"]

    for item in value:
        if isinstance(item, dict) and item.get("text"):
            return item["text"]

    return ""


def field_text(column: str, value: Any) -> str:
    if value is None:
        return ""

    if column in LOCALIZED_COLUMNS:
        return " | ".join(localized_texts(value))

    if column in LIST_COLUMNS:
        return ", ".join(value or [])

    return value or ""


def compose_embedding_text(row: dict[str, Any]) -> str:
    parts = []
    for column in EMBEDDING_COLUMNS:
        text = field_text(column, row.get(column))
        if text:
            parts.append(f"{FIELD_LABELS[column]}: {text}")

    return "\n".join(parts)


def truncate_text(text: str, encoding: tiktoken.Encoding, max_tokens: int) -> tuple[str, int]:
    tokens = encoding.encode(text)
    token_count = len(tokens)

    if token_count <= max_tokens:
        return text, token_count

    return encoding.decode(tokens[:max_tokens]), token_count


def part_path(output_dir: Path, part_index: int) -> Path:
    return output_dir / f"part-{part_index:06d}.parquet"


def existing_output_state(output_dir: Path) -> OutputState:
    existing_parts = sorted(output_dir.glob("part-*.parquet"))
    existing_rows = 0
    next_part_index = 0

    for path in existing_parts:
        existing_rows += pq.ParquetFile(path).metadata.num_rows
        stem_index = path.stem.removeprefix("part-")
        if stem_index.isdigit():
            next_part_index = max(next_part_index, int(stem_index) + 1)

    return OutputState(
        existing_rows=existing_rows,
        next_part_index=next_part_index,
    )


def prepare_output_dir(output_dir: Path, overwrite: bool, resume: bool) -> OutputState:
    output_dir.mkdir(parents=True, exist_ok=True)
    existing_parts = sorted(output_dir.glob("part-*.parquet"))

    if overwrite and resume:
        raise RuntimeError("Use either --overwrite or --resume, not both.")

    if existing_parts and not overwrite and not resume:
        raise RuntimeError(
            f"{output_dir} already contains embedding parts. "
            "Use --overwrite, --resume, or choose a different --output-dir."
        )

    if overwrite:
        for path in existing_parts:
            path.unlink()
        log_event(
            logging.INFO,
            "output_parts_cleared",
            output_dir=str(output_dir),
            removed_parts=len(existing_parts),
        )
        return OutputState(existing_rows=0, next_part_index=0)

    state = existing_output_state(output_dir)
    if resume:
        log_event(
            logging.INFO,
            "resume_detected_existing_output",
            output_dir=str(output_dir),
            existing_rows=state.existing_rows,
            next_part_index=state.next_part_index,
        )

    return state

def write_metadata(output_dir: Path, metadata: dict[str, Any]) -> None:
    metadata_path = output_dir / "_metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def create_client(config: EmbeddingConfig) -> AzureOpenAI:
    log_event(
        logging.INFO,
        "embedding_client_configured",
        endpoint=config.endpoint,
        deployment=config.deployment,
        api_version=config.api_version,
        dimensions=config.dimensions,
    )
    return AzureOpenAI(
        api_key=config.api_key,
        azure_endpoint=config.endpoint,
        api_version=config.api_version,
        max_retries=0,
        timeout=90,
    )


def embed_batch(
    client: AzureOpenAI,
    deployment: str,
    dimensions: int,
    texts: list[str],
    api_batch_index: int,
    rows_seen: int,
    token_count: int,
    max_attempts: int = DEFAULT_EMBEDDING_MAX_ATTEMPTS,
) -> tuple[list[list[float]], str]:
    response = None
    for attempt in range(max_attempts):
        request_started_at = time.monotonic()
        log_event(
            logging.INFO,
            "embedding_request_started",
            api_batch=api_batch_index,
            attempt=attempt + 1,
            rows=len(texts),
            total_rows_seen=rows_seen,
            tokens=token_count,
            dimensions=dimensions,
        )
        try:
            response = client.embeddings.create(
                model=deployment,
                input=texts,
                encoding_format="float",
                dimensions=dimensions,
            )
            log_event(
                logging.INFO,
                "embedding_request_succeeded",
                api_batch=api_batch_index,
                attempt=attempt + 1,
                rows=len(texts),
                total_rows_seen=rows_seen,
                elapsed_seconds=round(time.monotonic() - request_started_at, 2),
            )
            break
        except (RateLimitError, APITimeoutError, APIConnectionError, APIStatusError) as exc:
            status_code = getattr(exc, "status_code", None)
            response_headers = getattr(getattr(exc, "response", None), "headers", {})
            request_id = None
            if response_headers:
                request_id = (
                    response_headers.get("x-request-id")
                    or response_headers.get("apim-request-id")
                    or response_headers.get("x-ms-request-id")
                )
            safe_headers = safe_response_headers(response_headers)

            event = (
                "embedding_request_rate_limited"
                if isinstance(exc, RateLimitError) or status_code == 429
                else "embedding_request_failed_retryable"
            )
            if attempt == max_attempts - 1:
                final_event = (
                    "embedding_request_server_error_final"
                    if status_code is not None and status_code >= 500
                    else "embedding_request_failed_final"
                )
                log_event(
                    logging.ERROR,
                    final_event,
                    api_batch=api_batch_index,
                    attempt=attempt + 1,
                    rows=len(texts),
                    total_rows_seen=rows_seen,
                    tokens=token_count,
                    error_type=type(exc).__name__,
                    status_code=status_code,
                    request_id=request_id,
                    response_headers=safe_headers,
                    elapsed_seconds=round(time.monotonic() - request_started_at, 2),
                )
                raise

            retry_after = 0.0
            if response_headers is not None:
                try:
                    retry_after = float(response_headers.get("retry-after", 0))
                except (TypeError, ValueError):
                    retry_after = 0.0

            sleep_seconds = retry_after or min(2**attempt, 30)
            log_event(
                logging.WARNING,
                event,
                api_batch=api_batch_index,
                attempt=attempt + 1,
                next_attempt=attempt + 2,
                rows=len(texts),
                total_rows_seen=rows_seen,
                tokens=token_count,
                error_type=type(exc).__name__,
                status_code=status_code,
                request_id=request_id,
                response_headers=safe_headers,
                retry_after_header=retry_after or None,
                sleep_seconds=sleep_seconds,
                elapsed_seconds=round(time.monotonic() - request_started_at, 2),
            )
            time.sleep(sleep_seconds)

    if response is None:
        raise RuntimeError("Embedding request did not return a response.")

    model = response.model
    vectors = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
    return vectors, model


def embed_batch_with_split_fallback(
    client: AzureOpenAI,
    deployment: str,
    dimensions: int,
    texts: list[str],
    *,
    api_batch_index: int,
    rows_seen: int,
    token_count: int,
    split_depth: int = 0,
) -> tuple[list[list[float]], str]:
    try:
        return embed_batch(
            client,
            deployment,
            dimensions,
            texts,
            api_batch_index=api_batch_index,
            rows_seen=rows_seen,
            token_count=token_count,
            max_attempts=(
                SPLITTABLE_SERVER_ERROR_ATTEMPTS
                if len(texts) > 1
                else DEFAULT_EMBEDDING_MAX_ATTEMPTS
            ),
        )
    except APIStatusError as exc:
        status_code = getattr(exc, "status_code", None)
        if status_code is None or status_code < 500 or len(texts) <= 1:
            raise

        midpoint = len(texts) // 2
        left_texts = texts[:midpoint]
        right_texts = texts[midpoint:]
        left_tokens = sum_text_tokens(left_texts)
        right_tokens = token_count - left_tokens
        log_event(
            logging.WARNING,
            "embedding_request_split_after_server_error",
            api_batch=api_batch_index,
            total_rows_seen=rows_seen,
            tokens=token_count,
            status_code=status_code,
            error_type=type(exc).__name__,
            split_depth=split_depth,
            left_rows=len(left_texts),
            right_rows=len(right_texts),
            rows=len(texts),
        )
        left_vectors, left_model = embed_batch_with_split_fallback(
            client,
            deployment,
            dimensions,
            left_texts,
            api_batch_index=api_batch_index,
            rows_seen=rows_seen - len(right_texts),
            token_count=left_tokens,
            split_depth=split_depth + 1,
        )
        right_vectors, right_model = embed_batch_with_split_fallback(
            client,
            deployment,
            dimensions,
            right_texts,
            api_batch_index=api_batch_index,
            rows_seen=rows_seen,
            token_count=right_tokens,
            split_depth=split_depth + 1,
        )
        return left_vectors + right_vectors, left_model or right_model


def sum_text_tokens(texts: list[str]) -> int:
    encoding = tiktoken.get_encoding("cl100k_base")
    return sum(len(encoding.encode(text)) for text in texts)


def rows_to_table(
    rows: list[dict[str, Any]],
    vectors: list[list[float]],
    *,
    model: str,
    deployment: str,
) -> pa.Table:
    dimension = len(vectors[0]) if vectors else 0
    arrays = [
        pa.array([row.get("code") for row in rows], type=pa.string()),
        pa.array(
            [preferred_localized_text(row.get("product_name")) for row in rows],
            type=pa.string(),
        ),
        pa.array([row.get("brands") for row in rows], type=pa.string()),
        pa.array([row.get("categories") for row in rows], type=pa.string()),
        pa.array([row.get("categories_tags") for row in rows], type=pa.list_(pa.string())),
        pa.array([row.get("food_groups_tags") for row in rows], type=pa.list_(pa.string())),
        pa.array([row.get("allergens_tags") for row in rows], type=pa.list_(pa.string())),
        pa.array([row.get("traces_tags") for row in rows], type=pa.list_(pa.string())),
        pa.array([row.get("nutriscore_grade") for row in rows], type=pa.string()),
        pa.array([row.get("availability") for row in rows], type=AVAILABILITY_TYPE),
        pa.array([row["embedding_text"] for row in rows], type=pa.string()),
        pa.array([row["embedding_token_count"] for row in rows], type=pa.int32()),
        pa.array([row["embedding_was_truncated"] for row in rows], type=pa.bool_()),
        pa.array([model for _ in rows], type=pa.string()),
        pa.array([deployment for _ in rows], type=pa.string()),
        pa.array([dimension for _ in rows], type=pa.int32()),
        pa.array(vectors, type=pa.list_(pa.float32())),
    ]
    return pa.Table.from_arrays(
        arrays,
        schema=OUTPUT_SCHEMA,
    )


def embed_rows(
    *,
    config: EmbeddingConfig,
    rows: list[dict[str, Any]],
    api_batch_index: int,
    rows_seen: int,
) -> EmbeddedBatch:
    client = create_client(config)
    texts = [row["embedding_text"] for row in rows]
    log_event(
        logging.INFO,
        "embedding_api_batch_ready",
        api_batch=api_batch_index,
        total_rows_seen=rows_seen,
        **batch_diagnostics(rows),
    )
    vectors, model = embed_batch_with_split_fallback(
        client,
        config.deployment,
        config.dimensions,
        texts,
        api_batch_index=api_batch_index,
        rows_seen=rows_seen,
        token_count=sum(row["embedding_token_count"] for row in rows),
    )

    if vectors and len(vectors[0]) != config.dimensions:
        raise RuntimeError(
            f"Expected {config.dimensions} dimensions, got {len(vectors[0])}."
        )

    return EmbeddedBatch(
        rows=rows,
        vectors=vectors,
        model=model,
        dimension=len(vectors[0]) if vectors else 0,
        truncated_rows=sum(1 for row in rows if row["embedding_was_truncated"]),
    )


class OutputPartWriter:
    def __init__(
        self,
        *,
        output_dir: Path,
        rows_per_output_file: int,
        deployment: str,
        initial_part_index: int = 0,
        initial_total_rows: int = 0,
    ) -> None:
        self.output_dir = output_dir
        self.rows_per_output_file = rows_per_output_file
        self.deployment = deployment
        self.part_index = initial_part_index
        self.total_rows = initial_total_rows
        self.rows: list[dict[str, Any]] = []
        self.vectors: list[list[float]] = []
        self.model = ""

    def append(self, batch: EmbeddedBatch) -> None:
        self.model = batch.model or self.model
        start = 0
        while start < len(batch.rows):
            remaining_capacity = self.rows_per_output_file - len(self.rows)
            end = min(start + remaining_capacity, len(batch.rows))
            self.rows.extend(batch.rows[start:end])
            self.vectors.extend(batch.vectors[start:end])
            start = end

            if len(self.rows) >= self.rows_per_output_file:
                self.flush()

    def flush(self) -> None:
        if not self.rows:
            return

        output_path = part_path(self.output_dir, self.part_index)
        table = rows_to_table(
            self.rows,
            self.vectors,
            model=self.model,
            deployment=self.deployment,
        )
        pq.write_table(table, output_path, compression="zstd")
        rows_written = len(self.rows)
        self.total_rows += rows_written
        print(
            json.dumps(
                {
                    "part": self.part_index,
                    "rows_written": rows_written,
                    "total_rows": self.total_rows,
                    "dimension": len(self.vectors[0]) if self.vectors else 0,
                    "truncated_in_part": sum(
                        1 for row in self.rows if row["embedding_was_truncated"]
                    ),
                    "path": str(output_path),
                }
            ),
            flush=True,
        )
        self.part_index += 1
        self.rows = []
        self.vectors = []


def iter_embedding_rows(
    input_path: Path,
    *,
    batch_size: int,
    max_batch_tokens: int,
    limit: int | None,
    skip_rows: int,
    encoding: tiktoken.Encoding,
    max_tokens: int,
) -> Iterator[tuple[list[dict[str, Any]], int]]:
    columns = sorted(set(METADATA_COLUMNS + EMBEDDING_COLUMNS))
    scanned = 0
    produced = 0
    rows: list[dict[str, Any]] = []
    batch_tokens = 0

    for record_batch in pq.ParquetFile(input_path).iter_batches(
        batch_size=max(batch_size, 1),
        columns=columns,
    ):
        for row in record_batch.to_pylist():
            if scanned < skip_rows:
                scanned += 1
                continue

            if limit is not None and produced >= limit:
                break

            embedding_text = compose_embedding_text(row)
            truncated_text, original_token_count = truncate_text(
                embedding_text,
                encoding,
                max_tokens,
            )
            row["embedding_text"] = truncated_text
            row["embedding_token_count"] = min(original_token_count, max_tokens)
            row["embedding_was_truncated"] = original_token_count > max_tokens
            if row["embedding_was_truncated"]:
                log_event(
                    logging.WARNING,
                    "embedding_text_truncated",
                    code=row.get("code"),
                    original_tokens=original_token_count,
                    max_tokens=max_tokens,
                )
            row_tokens = row["embedding_token_count"]

            if rows and (
                len(rows) >= batch_size
                or batch_tokens + row_tokens > max_batch_tokens
            ):
                yield rows, produced
                rows = []
                batch_tokens = 0

            rows.append(row)
            batch_tokens += row_tokens
            scanned += 1
            produced += 1

        if limit is not None and produced >= limit:
            break

    if rows:
        yield rows, produced


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate Azure OpenAI embeddings for the candy parquet dataset.",
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--max-batch-tokens", type=int, default=7500)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--max-input-tokens", type=int, default=7500)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--dimensions", type=int, default=None)
    parser.add_argument("--rows-per-output-file", type=int, default=DEFAULT_ROWS_PER_OUTPUT_FILE)
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip source rows already present in output part files and continue with the next part number.",
    )
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    configure_logging(args.verbose)
    config = load_config(args.env_file)
    if args.dimensions is not None:
        if args.dimensions <= 0:
            raise RuntimeError("--dimensions must be positive.")
        config = replace(config, dimensions=args.dimensions)
    if args.rows_per_output_file <= 0:
        raise RuntimeError("--rows-per-output-file must be positive.")

    encoding = tiktoken.get_encoding("cl100k_base")
    output_state = prepare_output_dir(args.output_dir, args.overwrite, args.resume)

    metadata = {
        "input": str(args.input),
        "endpoint": config.endpoint,
        "model": config.model,
        "deployment": config.deployment,
        "api_version": config.api_version,
        "embedding_dimensions": config.dimensions,
        "embedding_columns": EMBEDDING_COLUMNS,
        "metadata_columns": METADATA_COLUMNS,
        "batch_size": args.batch_size,
        "max_batch_tokens": args.max_batch_tokens,
        "max_input_tokens": args.max_input_tokens,
        "concurrency": args.concurrency,
        "rows_per_output_file": args.rows_per_output_file,
        "limit": args.limit,
        "resume": args.resume,
        "skipped_existing_rows": output_state.existing_rows,
        "started_at_unix": int(time.time()),
    }
    write_metadata(args.output_dir, metadata)

    total_rows = 0
    total_truncated = 0
    model = ""
    futures: dict[Future[EmbeddedBatch], tuple[int, int]] = {}
    pending_results: dict[int, tuple[EmbeddedBatch, int]] = {}
    next_result_index = 0
    output_writer = OutputPartWriter(
        output_dir=args.output_dir,
        rows_per_output_file=args.rows_per_output_file,
        deployment=config.deployment,
        initial_part_index=output_state.next_part_index,
        initial_total_rows=output_state.existing_rows,
    )
    part_iterator = enumerate(
        iter_embedding_rows(
            args.input,
            batch_size=args.batch_size,
            max_batch_tokens=args.max_batch_tokens,
            limit=args.limit,
            skip_rows=output_state.existing_rows,
            encoding=encoding,
            max_tokens=args.max_input_tokens,
        )
    )

    def collect_done(done_futures: set[Future[EmbeddedBatch]]) -> None:
        nonlocal model, next_result_index, total_truncated
        for future in done_futures:
            api_batch_index, rows_seen = futures.pop(future)
            pending_results[api_batch_index] = (future.result(), rows_seen)

        while next_result_index in pending_results:
            result, rows_seen = pending_results.pop(next_result_index)
            model = result.model
            total_truncated += result.truncated_rows
            output_writer.append(result)
            print(
                json.dumps(
                    {
                        "api_batch": next_result_index,
                        "api_rows": len(result.rows),
                        "api_total_rows_seen": output_state.existing_rows + rows_seen,
                        "buffered_output_rows": len(output_writer.rows),
                        "dimension": result.dimension,
                        "truncated_in_api_batch": result.truncated_rows,
                    }
                ),
                flush=True,
            )
            next_result_index += 1

    with ThreadPoolExecutor(max_workers=max(args.concurrency, 1)) as executor:
        for api_batch_index, (rows, total_rows) in part_iterator:
            future = executor.submit(
                embed_rows,
                config=config,
                rows=rows,
                api_batch_index=api_batch_index,
                rows_seen=output_state.existing_rows + total_rows,
            )
            futures[future] = (api_batch_index, total_rows)

            if len(futures) >= max(args.concurrency, 1):
                done, _ = wait(futures, return_when=FIRST_COMPLETED)
                collect_done(done)

        while futures:
            done, _ = wait(futures, return_when=FIRST_COMPLETED)
            collect_done(done)

    output_writer.flush()
    metadata.update(
        {
            "completed_at_unix": int(time.time()),
            "rows_written": output_writer.total_rows,
            "model": model,
            "truncated_rows": total_truncated,
            "output_parts": output_writer.part_index,
            "new_rows_written": output_writer.total_rows - output_state.existing_rows,
        }
    )
    write_metadata(args.output_dir, metadata)


if __name__ == "__main__":
    main()
