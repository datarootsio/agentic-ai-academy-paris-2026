---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Reusable search

## Open the shelf — make one capability reusable

---

<!-- _class: section -->

# Part 1 · Open the shelf

## Make one capability reusable — pick a door, defend it

---

## Brief

You built a RAG search in 2.1. It retrieves passages from a document corpus well.

Today, let *another* Claude use that search — yours, in Claude Code or Claude
Desktop.

---

## The shelf is yours to open

In 2.1 the search lived inside one app. How do you hand a capability to a Claude session?
(There's more than one way to do it).

* What do we need to include? What can we remove? How does that impact the complexity?
* What credentials does your solution need? What can you exclude?
* How can we make sure only the right people access it? 

---

## Your library

Same data as 2.1, same `PG_URL`: the shared server, ending in the database you
searched in 2.1.

* Your 2.1 library check was green: `.../rag_<your-name>?sslmode=require`
* It wasn't: `.../rag_trainer?sslmode=require` (the trainer's copy, read from it,
  never write to it)

Quick check: `SELECT count(*) FROM chunks;` returns 663.

---

## Tips

> Make it run locally first.

> Start simple.

---

<!-- _class: lead -->

# You opened the shelf

Now — what did you actually build?
