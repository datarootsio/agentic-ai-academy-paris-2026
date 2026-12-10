# uv on a slim Python 3.13 base — same interpreter as local dev and CI.
FROM ghcr.io/astral-sh/uv:python3.13-trixie-slim

# Don't buffer stdout/stderr (clean container logs); don't write .pyc files.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Install dependencies first, from the lockfile only, so this layer is cached
# and only re-runs when the deps change — not on every source edit.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# Now copy the source and install the project itself.
COPY src ./src
RUN uv sync --frozen --no-dev

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

# Serve the MCP server over HTTP for remote clients. Provide the Postgres
# connection (PG_URL) at runtime; for the `semantic`/`hybrid` (default) modes
# also provide Azure OpenAI creds (AZURE_OPENAI_ENDPOINT / AZURE_OPENAI_API_KEY)
# so the tool can embed the query. The `keyword` mode needs only PG_URL.
ENV MCP_TRANSPORT=http
EXPOSE 8000

CMD ["uv", "run", "--no-sync", "book-search-mcp"]
