"""Unit tests for the Notion scraper and KB loader, with Selenium mocked.

No browser is started: ``webdriver.Chrome``, ``Service`` and ``WebDriverWait``
are patched on the ``qna_bot.scrape`` module, so the tests run without Chrome.
"""

from pathlib import Path
from unittest.mock import Mock

import pytest
from selenium.common.exceptions import TimeoutException, WebDriverException

from qna_bot import scrape
from qna_bot.scrape import URLS, load_kb, write_snapshot


def _element(text: str) -> Mock:
    element = Mock()
    element.text = text
    return element


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """A fake Chrome driver whose page has a heading and a body."""
    fake = Mock()
    fake.find_element.side_effect = [_element("Heading"), _element("Body")]
    monkeypatch.setattr(scrape.webdriver, "Chrome", Mock(return_value=fake))
    monkeypatch.setattr(scrape, "WebDriverWait", Mock())
    return fake


def test_scrape_returns_heading_and_content(driver: Mock) -> None:
    result = scrape.scrape("https://example.notion.site/page")

    assert result == "Heading\nBody"
    driver.get.assert_called_once_with("https://example.notion.site/page")
    driver.quit.assert_called_once()


def test_scrape_returns_empty_string_on_timeout(
    driver: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    wait = Mock()
    wait.return_value.until.side_effect = TimeoutException("too slow")
    monkeypatch.setattr(scrape, "WebDriverWait", wait)

    result = scrape.scrape("https://example.notion.site/page")

    assert result == ""
    driver.quit.assert_called_once()


def test_scrape_uses_configured_chrome_binary_and_driver(
    driver: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = Mock()
    monkeypatch.setattr(scrape, "Service", service)

    scrape.scrape(
        "https://example.notion.site/page",
        chrome_binary="/usr/bin/chromium",
        chromedriver="/usr/bin/chromedriver",
    )

    service.assert_called_once_with(executable_path="/usr/bin/chromedriver")
    options = scrape.webdriver.Chrome.call_args.kwargs["options"]
    assert options.binary_location == "/usr/bin/chromium"


def test_scrape_lets_selenium_find_chrome_when_unconfigured(
    driver: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = Mock()
    monkeypatch.setattr(scrape, "Service", service)

    scrape.scrape("https://example.notion.site/page")

    service.assert_called_once_with(executable_path=None)
    options = scrape.webdriver.Chrome.call_args.kwargs["options"]
    assert not options.binary_location


def test_load_kb_reads_local_file(tmp_path: Path) -> None:
    kb = tmp_path / "kb.txt"
    kb.write_text("Dataroots was founded in 2016.", encoding="utf-8")

    assert load_kb(local_file=str(kb)) == "Dataroots was founded in 2016."


def test_load_kb_joins_pages_and_skips_failed_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = dict(zip(URLS, ["Alpha", "", "Gamma"], strict=True))
    fake_scrape = Mock(side_effect=lambda url, **_: pages[url])
    monkeypatch.setattr(scrape, "scrape", fake_scrape)

    result = load_kb(chrome_binary="/usr/bin/chromium", chromedriver="/drv")

    assert result == "Alpha\n\nGamma"
    assert fake_scrape.call_count == len(URLS)
    assert fake_scrape.call_args.kwargs == {
        "chrome_binary": "/usr/bin/chromium",
        "chromedriver": "/drv",
    }


def test_load_kb_raises_when_every_page_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scrape, "scrape", Mock(return_value=""))

    with pytest.raises(RuntimeError, match="No content"):
        load_kb()


def test_scrape_presents_a_regular_chrome_user_agent(driver: Mock) -> None:
    """Notion's front challenges the default ``HeadlessChrome`` user agent."""
    scrape.scrape("https://example.notion.site/page")

    options = scrape.webdriver.Chrome.call_args.kwargs["options"]
    assert "--headless=new" in options.arguments
    user_agents = [a for a in options.arguments if a.startswith("--user-agent=")]
    assert len(user_agents) == 1
    assert "HeadlessChrome" not in user_agents[0]


def test_load_kb_falls_back_to_snapshot_when_every_page_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = tmp_path / "kb_snapshot.md"
    snapshot.write_text("SNAPSHOT", encoding="utf-8")
    monkeypatch.setattr(scrape, "scrape", Mock(return_value=""))

    assert load_kb(fallback_file=str(snapshot)) == "SNAPSHOT"


def test_load_kb_prefers_live_pages_over_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = tmp_path / "kb_snapshot.md"
    snapshot.write_text("SNAPSHOT", encoding="utf-8")
    monkeypatch.setattr(scrape, "scrape", Mock(return_value="LIVE"))

    assert "SNAPSHOT" not in load_kb(fallback_file=str(snapshot))


def test_scrape_returns_empty_string_when_chrome_cannot_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        scrape.webdriver,
        "Chrome",
        Mock(side_effect=WebDriverException("cannot find Chrome binary")),
    )

    assert scrape.scrape("https://example.notion.site/page") == ""


def test_load_kb_prefers_complete_snapshot_over_partial_scrape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = tmp_path / "kb_snapshot.txt"
    snapshot.write_text("SNAPSHOT", encoding="utf-8")
    pages = dict(zip(URLS, ["Alpha", "", "Gamma"], strict=True))
    monkeypatch.setattr(scrape, "scrape", Mock(side_effect=lambda url, **_: pages[url]))

    assert load_kb(fallback_file=str(snapshot)) == "SNAPSHOT"


def test_load_kb_rejects_an_empty_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = tmp_path / "kb_snapshot.txt"
    snapshot.write_text("  \n", encoding="utf-8")
    monkeypatch.setattr(scrape, "scrape", Mock(return_value=""))

    with pytest.raises(RuntimeError, match="no snapshot"):
        load_kb(fallback_file=str(snapshot))


def test_write_snapshot_writes_only_a_complete_scrape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "kb_snapshot.txt"
    target.write_text("OLD", encoding="utf-8")
    monkeypatch.setattr(scrape, "scrape", Mock(side_effect=["A", "", "C"]))

    with pytest.raises(RuntimeError, match="2/3"):
        write_snapshot(target)

    assert target.read_text(encoding="utf-8") == "OLD"  # untouched on failure


def test_write_snapshot_replaces_the_file_on_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "kb_snapshot.txt"
    target.write_text("OLD", encoding="utf-8")
    monkeypatch.setattr(scrape, "scrape", Mock(side_effect=["A", "B", "C"]))

    write_snapshot(target)

    assert target.read_text(encoding="utf-8") == "A\n\nB\n\nC"


def test_load_kb_keeps_partial_pages_when_the_snapshot_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = dict(zip(URLS, ["Alpha", "", "Gamma"], strict=True))
    monkeypatch.setattr(scrape, "scrape", Mock(side_effect=lambda url, **_: pages[url]))

    result = load_kb(fallback_file=str(tmp_path / "missing.txt"))

    assert result == "Alpha\n\nGamma"


def test_load_kb_rejects_an_empty_local_file(tmp_path: Path) -> None:
    kb = tmp_path / "kb.txt"
    kb.write_text("", encoding="utf-8")

    with pytest.raises(RuntimeError, match="empty"):
        load_kb(local_file=str(kb))
