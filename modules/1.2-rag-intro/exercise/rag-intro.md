---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# RAG intro

## Day 1: get a library ready to be searched

---

## The Problem

Your Q&A bot answers questions by putting the document in its system prompt.

Now the documents are **huge**: whole books, and more are coming. They can't be
stuffed in the system prompt of the Q&A bot anymore.

**What can we do?**

---

## The Dataset

Two public-domain books on beer history, roughly **265,000 words** of plain text:

- [**The Curiosities of Ale & Beer**, John Bickerdyke, 1889](https://www.gutenberg.org/files/55602/55602-0.txt)
- [**Beer: Its History and Its Economic Value**, F.W. Salem, 1880](https://www.gutenberg.org/cache/epub/76262/pg76262.txt)

**Caveat:** the original links seem to be down. Use these ones instead:

- The Curiosities of Ale & Beer: https://gutenberg.pglaf.org/5/5/6/0/55602/55602-0.txt
- Beer: Its History and Its Economic Value: https://gutenberg.pglaf.org/cache/epub/76262/pg76262.txt

> Skim the books. How many tokens is that? What would one question cost if you sent
> it all?

---

## Constraints

- The model stays **inside Azure, in the EU**: use `text-embedding-3-large`, on
  your Azure AI Foundry resource.
- **Start on your laptop.** Keep what you compute in files on your machine and
  search it there. No database needed to prove your idea works.
- **Then move to the shared Azure Postgres server** (`pgvector` allowed). Create
  **your own database** on it and put your tables there. **Do not create a new
  server on Azure.**
- The server and its login are shared by the whole class. Work only in **your**
  database. Inside yours, anything goes: if you break it, find out why and
  rebuild it.
- Stuck? Ask your trainer. Help is available.

---

## Your Challenge

Make the books **ready to be searched**, so that tomorrow a bot can answer
questions about them without reading everything. Work as a group: **before you
write any code**, talk through how you'd approach it and sketch a proposal together.

We'll go in rounds: each group proposes, we discuss as a room, then you refine.

### Some questions to get you going

* To answer one question, how much of the library does the model actually need?
* A user asks about "popular drinks in London". The book says "the favourite beverage of the capital". How would you still find that passage?
* What can be done **once, ahead of time**, and what has to happen on **every question**?
* If you cut the books into pieces, how big should a piece be?
* Where do you keep the result so that you never compute it twice? A file is fine for two books. What about 10,000?

> **Hint:** look up *Retrieval-Augmented Generation (RAG)*. Today you build only the part that happens **before** anyone asks a question.

---

## What Your Pipeline Must Produce

**First, locally:** your pieces and what you computed for them, saved in files,
and a search that returns the passages **closest in meaning** to an example
question.

**Then, on the shared server:** a `chunks` table in **your own database**, which
tomorrow's bot will search:

```sql
-- columns: id · source · content · embedding vector(1536)
SELECT source, count(*) FROM chunks GROUP BY source;
```

And proof that it works: the same question, now answered by a SQL query.

> **Nice to have:** re-running your pipeline doesn't create duplicates, and you can
> explain **every step** of it in the debrief: what it does, and why.

---

<!-- _class: section -->

# Your turn

Coding time!

---

<!-- _class: dark -->

## Your resources

An **Azure AI Foundry** resource with a `text-embedding-3-large` deployment.

Your laptop, for the first version.

A shared **Postgres server** with `pgvector` allowed. You create **your own
database** on it; nothing new on Azure.

---

## Resource Group & Postgres

**Azure resource group:** `rg-a3-202612`. The shared server lives here.

**Postgres** (Flexible Server `agentic-ai-academy`). One login for the whole
class: your trainer shares it. Pick a database name that is clearly yours, e.g.
`rag_<yourname>`:

```
PG_URL=postgresql://<shared-user>:<shared-password>@agentic-ai-academy.postgres.database.azure.com:5432/rag_<yourname>?sslmode=require
```

---

## Tips

> **Look at your data after every step.** Open the files, print a few pieces, read
> them. Most bugs are visible before any code fails.

> Try everything on a **small sample** first. Then run the whole library.

> Calling the embedding model costs time and money. **Save what it returns** and don't call it twice for the same text.

> Your rate limit is real: send texts in batches, and not all batches at once.

> Check how many dimensions your embedding model returns, and how many `pgvector` can index.

> Use [Pydantic AI](https://pydantic.dev/docs/ai/overview/) for embeddings, and
> [psycopg](https://www.psycopg.org/psycopg3/docs/) + [pgvector](https://github.com/pgvector/pgvector) for Postgres.
