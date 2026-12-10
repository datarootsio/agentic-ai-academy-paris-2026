# News sources for the scraping task

Pick a `<TOPIC>` you actually care about — your football club, your city, a tech
beat, a crypto coin, a company. URL-encode spaces as `+` (e.g. `manchester+united`).

All of these are **no-auth** (no API key) and poll cleanly on a 10-minute cron.
Start with **Google News RSS** — it's the most reliable and works for any topic.

## 1. Google News RSS — the default

```
https://news.google.com/rss/search?q=<TOPIC>&hl=en-US&gl=US&ceid=US:en
```

- Returns ~50–100 recent items: title, source, publish date, link.
- No key, works for any keyword. Article links are opaque Google redirects — fine
  for "summarize the headlines"; follow the redirect if you want the full text.

## 2. Hacker News (Algolia) — best for tech topics

```
https://hn.algolia.com/api/v1/search_by_date?query=<TOPIC>&tags=story
```

- Clean JSON, no key, sorted newest-first. Great when `<TOPIC>` is technical.

## 3. GDELT — the firehose (advanced)

- Article-List RSS, rolling 15-minute window, updates every minute.
- DOC 2.0 API for topic queries returning JSON. Higher volume, noisier — use when
  you want *everything* and will filter in the agent.

## 4. Reddit RSS — user-generated, and the interesting one

```
https://old.reddit.com/search.rss?q=<TOPIC>&sort=new
https://old.reddit.com/r/<subreddit>/.rss
```

- Works without auth, **but** Reddit 403s requests without a real `User-Agent`, and
  `old.reddit.com` is more reliable than `www`. Tell the agent to send a normal
  browser User-Agent. Blocks can be intermittent (minutes to days).
- **Why we include it on purpose:** Reddit is *user-generated content* — anyone can
  write a post or comment. So when your agent scrapes Reddit, it is ingesting
  **arbitrary, attacker-controllable text** straight into its context. Hold that
  thought for the "what could go wrong?" debrief: this is the cleanest real example
  of the *untrusted external content* leg of the Lethal Trifecta.

---

> Reliability note: the live agent loop needs a working model (your Claude
> subscription, or the MiniMax backup). If a source flakes (Reddit 403, a paywalled
> link), switch `<TOPIC>` or fall back to Google News RSS — don't get stuck on one
> feed.
