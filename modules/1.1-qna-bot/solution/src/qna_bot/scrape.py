"""The knowledge base: scrape the public Dataroots Notion pages.

Notion renders its pages client-side, so a plain HTTP GET returns an empty
shell. A headless Chrome/Chromium (driven by Selenium) loads each page and reads
the rendered text. The app calls :func:`load_kb` once at startup and keeps the
result in memory, so the browser never runs on the request path.
"""

import logging
import sys
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import (
    NoSuchElementException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

logger = logging.getLogger(__name__)

# The pages and their URLs don't change, so they are hardcoded (as the brief allows).
URLS = (
    "https://dataroots.notion.site/about-dataroots",
    "https://dataroots.notion.site/diversity-at-dataroots",
    "https://dataroots.notion.site/about-rootsacademy",
)

# Headless Chrome announces itself as "HeadlessChrome", and Notion's front end
# answers that with a "Just a moment..." challenge page instead of the content
# (seen from a Linux container; a desktop run may get through). A regular Chrome
# user agent gets the real page.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
)


def scrape(url: str, chrome_binary: str = "", chromedriver: str = "") -> str:
    """Return a Notion page's heading and content, or ``""`` if it fails to load.

    Args:
        url: Public Notion page URL.
        chrome_binary: Path to the Chrome/Chromium binary; empty lets Selenium
            find an installed Chrome.
        chromedriver: Path to the matching chromedriver; empty lets Selenium
            Manager resolve one.

    Returns:
        The page heading and body text joined by a newline. A failure is logged
        and returns ``""`` so one broken page doesn't take the others down.
    """
    options = webdriver.ChromeOptions()
    if chrome_binary:
        options.binary_location = chrome_binary
    options.add_argument("--headless=new")
    options.add_argument(f"--user-agent={USER_AGENT}")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    try:
        driver = webdriver.Chrome(
            service=Service(executable_path=chromedriver or None), options=options
        )
    except WebDriverException:
        logger.exception("Could not start Chrome to scrape %s", url)
        return ""

    try:
        driver.get(url)
        WebDriverWait(driver, timeout=10).until(
            EC.presence_of_element_located((By.CLASS_NAME, "notion-page-content"))
        )
        heading = driver.find_element(By.CLASS_NAME, "layout-content").text
        main_content = driver.find_element(By.CLASS_NAME, "notion-page-content").text
        return f"{heading}\n{main_content}"
    except (TimeoutException, NoSuchElementException, WebDriverException):
        logger.exception("Error scraping %s", url)
        return ""
    finally:
        driver.quit()


def _scrape_pages(chrome_binary: str, chromedriver: str) -> list[str]:
    """Scrape every page in :data:`URLS` and return the ones that loaded."""
    return [
        page
        for url in URLS
        if (page := scrape(url, chrome_binary=chrome_binary, chromedriver=chromedriver))
    ]


def _read_kb_file(path: str) -> str:
    """Return a KB file's text, refusing an empty file (it would mean no KB)."""
    text = Path(path).read_text(encoding="utf-8")
    if not text.strip():
        raise RuntimeError(f"Knowledge-base file {path} is empty.")
    return text


def load_kb(
    local_file: str = "",
    chrome_binary: str = "",
    chromedriver: str = "",
    fallback_file: str = "",
) -> str:
    """Return the knowledge-base text, from a local file or by scraping Notion.

    ``local_file`` is the offline escape hatch: when set, its contents are
    returned and no browser starts. Otherwise every page in :data:`URLS` is
    scraped.

    Notion's front end rate-limits repeated headless visits from one IP (a room
    full of people scraping on every restart gets there fast). When any page
    fails, the complete ``fallback_file`` snapshot (see :func:`write_snapshot`)
    is preferred over a partial scrape, with a warning. If there is no usable
    snapshot, the pages that did load are used.

    Raises:
        RuntimeError: if no page loaded and there is no usable snapshot, or a
            file source is empty, so the app fails at startup instead of
            answering everything with the fallback sentence.
    """
    if local_file:
        return _read_kb_file(local_file)

    pages = _scrape_pages(chrome_binary, chromedriver)
    if len(pages) == len(URLS):
        logger.info("Scraped %d chars from %d pages", sum(map(len, pages)), len(pages))
        return "\n\n".join(pages)

    logger.warning("Scraped only %d/%d pages", len(pages), len(URLS))
    if fallback_file:
        try:
            text = _read_kb_file(fallback_file)
        except (OSError, RuntimeError):
            logger.exception("Snapshot %s is unusable", fallback_file)
        else:
            logger.warning("Using the snapshot %s instead", fallback_file)
            return text
    if pages:
        return "\n\n".join(pages)
    raise RuntimeError("No content scraped from any Notion page, and no snapshot.")


def write_snapshot(path: Path, chrome_binary: str = "", chromedriver: str = "") -> None:
    """Scrape every page and save the KB to ``path``, only if all pages loaded.

    The file is written to a temporary sibling and moved into place, so a
    blocked or partial scrape never truncates the existing snapshot.

    Raises:
        RuntimeError: if any page failed; ``path`` is left untouched.
    """
    pages = _scrape_pages(chrome_binary, chromedriver)
    if len(pages) < len(URLS):
        raise RuntimeError(
            f"Scraped only {len(pages)}/{len(URLS)} pages; snapshot left unchanged."
        )
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text("\n\n".join(pages), encoding="utf-8")
    tmp.replace(path)
    logger.info("Wrote %s", path)


if __name__ == "__main__":
    # Refresh the snapshot: `uv run python -m qna_bot.scrape [path]`
    # (defaults to the solution's data/kb_snapshot.txt).
    logging.basicConfig(level=logging.INFO)
    default = Path(__file__).resolve().parents[2] / "data" / "kb_snapshot.txt"
    write_snapshot(Path(sys.argv[1]) if len(sys.argv) > 1 else default)
