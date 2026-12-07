---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Dataroots Q&A bot

## Your first GenAI app, live on Azure

---

## The brief

Website visitors keep asking the same questions. Marketing wants a bot on dataroots.io that answers them, using [our Notion knowledge base](https://dataroots.notion.site/about-dataroots), including all of its subpages.

When the answer isn't in the knowledge base, the bot replies:

> Life's a wobbly unicycle ride on a banana peel, so embrace the chaos and you might just land on something surprisingly awesome. 🍌

Not a hallucinated guess.

---

## Done when

No UI today. Just an API anyone can call: you're done when someone else gets an answer from your public endpoint.

```bash
curl https://<your-app>.azurecontainerapps.io/ask \
    -H 'Content-Type: application/json' \
    -d '{"question": "Do you build AI agents?"}'
```

```json
{"answer": "Yes, end to end: from the use case to production."}
```

The path and JSON shape are an example; the API design is yours. Ship browsable API docs with it (OpenAPI / Swagger UI).

---

## Hard constraints

- **Everything runs inside Azure.** The model comes from **Azure AI Foundry**: no direct calls to OpenAI, Gemini, Anthropic and co. Scraping the public Notion pages is the one call allowed outside Azure.
- **Data and resources stay in the EU.** Every resource lives in an EU region (West Europe, North Europe, Sweden Central, France Central).
- **The model:** deploy the smallest, latest GPT model available in Foundry (the Luna tier at the time of writing).
- **Hosting:** Azure Container Apps.

Beyond those, you choose the shape.

---

## What's already there for you

In your Azure subscription, an EU resource group is waiting: **`rg-agentic-ai-academy`**. Everything you build deploys into it.

Azure AI Foundry is **not** set up for you: create a Foundry resource in that resource group, in an EU region, and deploy the model there. Keep it after today's morning: this afternoon you deploy an embedding model on the same resource.

15 people share one resource group, so prefix your resource names with your initials.

---

## When you're done

Share on Teams:

- A link to a **git repo** with the project (personal GitHub/GitLab is fine)
- The deployed endpoint URL and its API docs URL
- *Optional*: notes on challenges, trade-offs, Azure gotchas, time spent

> 💡 **Be pragmatic.** We're not after perfect code. If you're nowhere close by the end, there's probably a simpler path.

---

## Evaluation

We'll send questions to your endpoint and check:

- **Correctness**: answers grounded in the pages
- **Conciseness**: to the point, no padding
- **Hallucinations**: does it stay in the banana lane when it doesn't know?
- **Functionality**: the endpoint is public, answers with JSON, and has API docs

---

## Freedom

- Tutorials, sample code, your favourite AI: all fair game
- Any framework you want
- We **only** expect you to understand your own code and explain it

Done early? Add streaming, conversation memory, or log tokens and cost per request.

---

<!-- _class: section -->

# Hints

A scraper to get you started, a fallback, and where to look for the rest.

---

## Starter code: scrape Notion

<style scoped>
pre { max-height: 440px; overflow: auto; }
</style>

Full file: `exercise/starter_scrape.py`.

```python
# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "selenium>=4.30.0",
# ]
# ///

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    WebDriverException,
)


def scrape(url: str) -> str:
    """Scrapes Notion website content."""

    options = webdriver.ChromeOptions()
    options.binary_location = "path/to/binary"  # e.g. `/usr/bin/google-chrome`
    options.add_argument("--headless=new")
    # Notion answers the default "HeadlessChrome" user agent with a challenge page.
    options.add_argument(
        "--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
    )
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")

    driver = webdriver.Chrome(service=Service(), options=options)

    try:
        driver.get(url)
        WebDriverWait(driver, timeout=10).until(
            EC.presence_of_element_located((By.CLASS_NAME, "notion-page-content"))
        )

        heading = driver.find_element(By.CLASS_NAME, "layout-content").text
        main_content = driver.find_element(By.CLASS_NAME, "notion-page-content").text
        return heading + "\n" + main_content
    except (TimeoutException, NoSuchElementException, WebDriverException) as e:
        print(f"Error scraping {url}: {e}")
        return ""
    finally:
        driver.quit()


if __name__ == "__main__":
    content = scrape(
        "https://gosia-.notion.site/Name-Surname-c92ca3817e24456089ccbb4f97652eba"
    )
    print(content)
```

You can safely assume the pages, subpages, and their URLs won't change.

---

## When Notion says "Just a moment..."

Notion's front end challenges headless browsers (the starter already sends a regular user agent for that) and rate-limits repeated visits from one IP, more so from a Linux container. With a room full of people scraping, you'll hit it.

- Don't scrape on every request.
- A text snapshot of the three pages is in `exercise/kb_snapshot.txt`. Use it as a fallback (or outright) when the scrape gets blocked.

---

## Getting it onto Azure

- **The model:** [deploy a model in Azure AI Foundry](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/deploy-foundry-models) and call it with the OpenAI SDK (or any framework on top of it).
- **The app:** [deploy a container to Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/quickstart-code-to-cloud). If you scrape inside the container, your image needs Chromium and chromedriver.
- Run `az login` first, and check every `--location` you type: lots of tooling defaults to a US region.

---

<!-- _class: lead -->

# Good luck. ✨
