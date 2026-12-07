# uv on a slim Python 3.13 base — same interpreter as local dev and CI.
FROM ghcr.io/astral-sh/uv:python3.13-trixie-slim

# Don't buffer stdout/stderr (clean container logs); don't write .pyc files.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Headless Chromium + its matching chromedriver from Debian, for the Notion
# scrape at startup. Pointing the app at both skips Selenium's driver download.
RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium chromium-driver \
    && rm -rf /var/lib/apt/lists/*
ENV CHROME_BINARY=/usr/bin/chromium \
    SE_AVOID_STATS=true \
    CHROMEDRIVER=/usr/bin/chromedriver

WORKDIR /app

# Install dependencies first, from the lockfile only, so this layer is cached
# and only re-runs when the deps change — not on every source edit.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# Now copy the source and install the project itself, plus the KB snapshot the
# app falls back on when Notion blocks the scrape.
COPY src ./src
COPY data ./data
ENV KB_FALLBACK_FILE=/app/data/kb_snapshot.txt
RUN uv sync --frozen --no-dev

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "qna_bot.main:app", "--host", "0.0.0.0", "--port", "8000"]
