---
marp: true
theme: dataroots
paginate: true
size: 16:9
---

<!-- _class: title -->
<!-- _paginate: skip -->

# Candy Counter

## Step 1: Find the ceiling

---

## Brief

You inherit the agentic candy shop from the last module.

Same tools. Same flow. One weak spot:

- how it finds candy.

Before you change anything, find out where it breaks.

---

## Probe

Look at the search the agent calls today.

- What does it actually compare between a query and a product?
- When a shopper means something the catalog never spells out, what can word-overlap return?

---

## Try to break it

Throw different kinds of queries at it:

- an exact brand or product name
- an idea with no shared words ("chewy mint candy for fresh breath")
- a vibe ("something for a holiday gift box")
- a query in another language

Which land? Which flop?

---

## Ask yourself

- Which query *types* does keyword search win?
- Which does it lose, and why?
- What would a search need to understand that words alone cannot?

---

## Output

A short note:

- where it wins
- where it breaks
- one hypothesis for what "better" would require

---

## Done

You can name the ceiling in one sentence.

You know which queries to come back and re-test later.
