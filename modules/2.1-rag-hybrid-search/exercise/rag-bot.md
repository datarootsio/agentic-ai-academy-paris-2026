---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# QnA Bot v2

## Day 2 — answer questions over the library you built yesterday

---

## The Problem

Yesterday afternoon (**1.2 RAG intro**) you turned two books into a library: passages, each with its embedding, in a `chunks` table in **your own database** (`rag_<your-name>`) on the shared Postgres server.

That library can't answer anything yet.

Your job: build the Q&A bot on top of it. A question comes in, the right passages come out, and the answer is built from them. In seconds.

---

## Step 0 — Is your library there?

Connect with yesterday's `PG_URL` (it ends in **your** database, `rag_<your-name>`) and check the table:

```sql
SELECT count(*), min(vector_dims(embedding)), max(vector_dims(embedding)) FROM chunks;
-- expected: 663 | 1536 | 1536
```

**Didn't finish 1.2, only got as far as the local version, or the numbers are off?** No problem: use the trainer's copy, built by the 1.2 reference solution. Change the end of your `PG_URL` to `/rag_trainer`. Everyone shares it: **read from it, never write to it**.

Whichever you pick, write it down: it is your `PG_URL` for the rest of the day.

---

## Constraints

- **Build on 1.2** — read from your own database (or `rag_trainer`). **No new database or server**, and no re-embedding the books: the library is done.
- **Portable beyond Azure** — favour components you could run on any cloud, or locally on your laptop.
- You must use the **model referenced** — `gpt-6-luna` for generation.
- Your API must expose **auto-generated docs at `/docs`**.
- Stuck? Ask your trainer — help is available.

---

## Your Challenge

Build a service that answers questions from your library. Work as a group — **before you write any code**, trace one question from the user to the answer and sketch a proposal together.

We'll go in rounds: each group proposes, we discuss as a room, then you refine.

### Some questions to get you going

* The words a user types won't match the words in the books. How do you still find the right passage?
* A precise brand name and a vague taste description both need good answers. Does one approach handle both?
* 663 passages are waiting. How many do you hand the model, and what if none of them fit?
* What has to happen on *every* question, and what did 1.2 already do once?
* What kind of performance can we expect? How would you tell a 6/10 bot from an 8/10 one?

---

## What Your Service Must Do

```
GET /ask?query=<your question>
→ {"answer": "..."}
```

> **Nice to have:** return the passages you used — e.g. `{"answer": "...", "sources": [...]}` — so each answer traces back to the source text.

Expose auto-generated docs at `/docs`. Run it locally with:

```bash
uvicorn app:app --reload
```

---

<!-- _class: section -->

# Your turn

Coding time!

---

<!-- _class: dark -->

## Your resources

The **shared Postgres server** from 1.2, with your library in your own database, and the same Azure OpenAI resource as yesterday.

You don't load any data today: everything you need is already in `chunks`.

---

## Postgres: the library from 1.2

Same `PG_URL` as yesterday: the shared login, ending in the database that holds your library. That's all your code needs.

```
PG_URL=postgresql://<username>:<password>@agentic-ai-academy.postgres.database.azure.com:5432/rag_<your-name>?sslmode=require
```

```sql
-- columns: id · source · content · embedding vector(1536)  (+ chunk_id in rag_trainer)
SELECT source, LEFT(content, 200) FROM chunks LIMIT 5;
```

Your vectors came from `text-embedding-3-large` at **1536 dimensions**. Keep that in mind.

---

## Tips

> **Get something working locally first.** Then deploy to Azure if you have time.

> Start with the simplest thing that could work. Get a score. Then improve it.

> Bad retrieval → bad answers, always. If the LLM is hallucinating, check what chunks you're passing it *before* touching the prompt.

> `public` stays on the search path: that's where the `vector` type lives.

> Use [Pydantic AI](https://pydantic.dev/docs/ai/overview/)
